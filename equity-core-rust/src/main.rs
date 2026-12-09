use axum::{extract::State, http::StatusCode, routing::get, Json, Router};
use redis::aio::ConnectionManager;
use serde::Serialize;
use sqlx::{postgres::PgPoolOptions, PgPool};
use std::{env, net::SocketAddr, time::Duration};
use tower_http::{cors::CorsLayer, trace::TraceLayer};
use tracing::{error, info};

#[derive(Clone)]
struct AppState {
    db: PgPool,
    redis: ConnectionManager,
    http: reqwest::Client,
    ai_engine_url: String,
    sociocrawler_base_url: String,
}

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

    let db = PgPoolOptions::new()
        .max_connections(10)
        .acquire_timeout(Duration::from_secs(5))
        .connect(&database_url)
        .await
        .expect("Failed to connect to PostgreSQL");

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
    };

    let app = Router::new()
        .route("/health", get(health_check))
        .route("/api/v1/system/connectivity", get(connectivity_check))
        .layer(CorsLayer::permissive())
        .layer(TraceLayer::new_for_http())
        .with_state(state);

    let addr: SocketAddr = bind_addr.parse().expect("Invalid BIND_ADDR");
    info!("equity-core-rust Security Gateway listening on http://{}", addr);

    let listener = tokio::net::TcpListener::bind(addr)
        .await
        .expect("Failed to bind TCP listener");
    axum::serve(listener, app).await.expect("Server error");
}

async fn health_check(
    State(state): State<AppState>,
) -> (StatusCode, Json<HealthResponse>) {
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
            phase: "phase-0-scaffolding",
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
