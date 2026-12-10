mod audit;
mod auth;
mod exact_sql;
mod pii_vault;
mod policy_guard;
mod state;

use axum::{
    extract::State,
    http::StatusCode,
    middleware,
    routing::{get, post},
    Json, Router,
};
use serde::Serialize;
use sqlx::postgres::PgPoolOptions;
use std::{env, net::SocketAddr, time::Duration};
use tower_http::cors::CorsLayer;
use tracing::{error, info};

use crate::state::{parse_vault_key, AppState};

#[derive(Serialize)]
struct HealthResponse {
    status: &'static str,
    service: &'static str,
    phase: &'static str,
    postgres: &'static str,
    redis: &'static str,
    ai_engine_url: String,
    sociocrawler_base_url: String,
}

#[derive(Serialize)]
struct ConnectivityResponse {
    status: &'static str,
    ai_engine_reachable: bool,
    sociocrawler_reachable: bool,
}

#[tokio::main]
async fn main() {
    tracing_subscriber::fmt()
        .with_env_filter(
            env::var("RUST_LOG").unwrap_or_else(|_| "info,equity_core_rust=debug".to_string()),
        )
        .init();

    let bind_addr = env::var("BIND_ADDR").unwrap_or_else(|_| "0.0.0.0:8080".to_string());
    let database_url = env::var("DATABASE_URL")
        .expect("DATABASE_URL must be set (e.g. postgres://equity_admin:...@postgres:5432/equity_ai)");
    let redis_url = env::var("REDIS_URL").unwrap_or_else(|_| "redis://redis:6379".to_string());
    let ai_engine_url =
        env::var("AI_ENGINE_URL").unwrap_or_else(|_| "http://equity-ai-langchain:8000".to_string());
    let sociocrawler_base_url = env::var("SOCIOCRAWLER_BASE_URL")
        .unwrap_or_else(|_| "http://10.10.10.41:3000".to_string());
    let internal_api_key = env::var("INTERNAL_API_KEY")
        .unwrap_or_else(|_| "eq_internal_dev_key_2026_change_me".to_string());
    let pii_vault_key_hex = env::var("PII_VAULT_KEY").unwrap_or_else(|_| {
        "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef".to_string()
    });
    let pii_vault_key = parse_vault_key(&pii_vault_key_hex).expect("Invalid PII_VAULT_KEY");
    let pii_vault_ttl_secs: u64 = env::var("PII_VAULT_TTL_SECONDS")
        .ok()
        .and_then(|v| v.parse().ok())
        .unwrap_or(1800);

    let db = PgPoolOptions::new()
        .max_connections(10)
        .acquire_timeout(Duration::from_secs(5))
        .connect(&database_url)
        .await
        .expect("Failed to connect to PostgreSQL");

    audit::ensure_audit_table(&db)
        .await
        .expect("Failed to ensure ai_audit_traces table");

    let redis_client = redis::Client::open(redis_url).expect("Invalid REDIS_URL");
    let redis = redis_client
        .get_connection_manager()
        .await
        .expect("Failed to connect to Redis");

    let http = reqwest::Client::builder()
        .timeout(Duration::from_secs(5))
        .build()
        .expect("Failed to build HTTP client");

    let state = AppState {
        db,
        redis,
        http,
        ai_engine_url,
        sociocrawler_base_url,
        internal_api_key,
        pii_vault_key,
        pii_vault_ttl_secs,
    };

    let app = Router::new()
        .route("/health", get(health_check))
        .route("/api/v1/system/connectivity", get(connectivity_check))
        // Phase 1: Reversible PII Vault
        .route("/api/v1/pii/tokenize", post(pii_vault::tokenize_handler))
        .route("/api/v1/pii/detokenize", post(pii_vault::detokenize_handler))
        // Phase 1: Policy-as-Code KYC Gate
        .route(
            "/api/v1/equity/kyc/verify",
            post(policy_guard::kyc_verify_handler),
        )
        // Phase 1: Exact SQL Engine (Anti-IDOR)
        .route(
            "/api/v1/equity/policies/lookup",
            post(exact_sql::policies_lookup_handler),
        )
        .route(
            "/api/v1/equity/claims/lookup",
            post(exact_sql::claims_lookup_handler),
        )
        .route(
            "/api/v1/equity/customer-360",
            post(exact_sql::customer_360_handler),
        )
        .layer(middleware::from_fn_with_state(
            state.clone(),
            auth::internal_auth_middleware,
        ))
        .layer(CorsLayer::permissive())
        .with_state(state);

    let addr: SocketAddr = bind_addr.parse().expect("Invalid BIND_ADDR");
    info!(
        "equity-core-rust Security Gateway (Phase 1) listening on http://{}",
        addr
    );

    let listener = tokio::net::TcpListener::bind(addr)
        .await
        .expect("Failed to bind TCP listener");
    axum::serve(listener, app).await.expect("Server error");
}

async fn health_check(State(state): State<AppState>) -> (StatusCode, Json<HealthResponse>) {
    let pg_ok = sqlx::query("SELECT 1")
        .execute(&state.db)
        .await
        .map_err(|e| error!("PostgreSQL healthcheck failed: {}", e))
        .is_ok();

    let mut redis_conn = state.redis.clone();
    let redis_ok = redis::cmd("PING")
        .query_async::<String>(&mut redis_conn)
        .await
        .map(|res| res == "PONG")
        .unwrap_or_else(|e| {
            error!("Redis healthcheck failed: {}", e);
            false
        });

    let all_ok = pg_ok && redis_ok;
    let code = if all_ok {
        StatusCode::OK
    } else {
        StatusCode::SERVICE_UNAVAILABLE
    };

    (
        code,
        Json(HealthResponse {
            status: if all_ok { "ok" } else { "degraded" },
            service: "equity-core-rust",
            phase: "phase-1-security-gateway",
            postgres: if pg_ok { "ok" } else { "error" },
            redis: if redis_ok { "ok" } else { "error" },
            ai_engine_url: state.ai_engine_url,
            sociocrawler_base_url: state.sociocrawler_base_url,
        }),
    )
}

async fn connectivity_check(State(state): State<AppState>) -> Json<ConnectivityResponse> {
    let ai_url = format!("{}/health", state.ai_engine_url.trim_end_matches('/'));
    let ai_ok = state
        .http
        .get(&ai_url)
        .send()
        .await
        .map(|r| r.status().is_success())
        .unwrap_or(false);

    let core_ok = state
        .http
        .get(&state.sociocrawler_base_url)
        .send()
        .await
        .map(|r| r.status().is_success() || r.status().is_redirection())
        .unwrap_or(false);

    Json(ConnectivityResponse {
        status: if ai_ok { "ok" } else { "partial" },
        ai_engine_reachable: ai_ok,
        sociocrawler_reachable: core_ok,
    })
}
