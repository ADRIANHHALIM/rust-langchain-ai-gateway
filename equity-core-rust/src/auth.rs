use axum::{
    extract::{Request, State},
    http::{HeaderName, HeaderValue, StatusCode},
    middleware::Next,
    response::{IntoResponse, Response},
    Json,
};
use serde_json::json;
use std::time::Instant;
use tracing::{info, warn};
use uuid::Uuid;

use crate::state::AppState;

#[derive(Clone, Debug)]
pub struct TraceId(pub String);

fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    let mut diff: u8 = 0;
    for (x, y) in a.iter().zip(b.iter()) {
        diff |= x ^ y;
    }
    diff == 0
}

/// Middleware:
/// 1. Generates or propagates `X-Trace-Id`.
/// 2. Enforces `X-Internal-API-Key` on all routes EXCEPT `/health`.
/// 3. Emits safe structured access logs (NEVER logs raw bodies or credentials).
pub async fn internal_auth_middleware(
    State(state): State<AppState>,
    mut req: Request,
    next: Next,
) -> Response {
    let start = Instant::now();
    let method = req.method().clone();
    let path = req.uri().path().to_string();

    let trace_id = req
        .headers()
        .get("x-trace-id")
        .and_then(|v| v.to_str().ok())
        .map(str::trim)
        .filter(|s| !s.is_empty() && s.len() <= 100)
        .map(ToOwned::to_owned)
        .unwrap_or_else(|| Uuid::new_v4().to_string());

    req.extensions_mut().insert(TraceId(trace_id.clone()));

    let mut res = if path == "/health" {
        next.run(req).await
    } else {
        let provided_key = req
            .headers()
            .get("x-internal-api-key")
            .and_then(|v| v.to_str().ok())
            .unwrap_or("");

        if !constant_time_eq(provided_key.as_bytes(), state.internal_api_key.as_bytes()) {
            warn!(
                trace_id = %trace_id,
                method = %method,
                path = %path,
                status = 401,
                "Rejected unauthorized internal API request"
            );
            (
                StatusCode::UNAUTHORIZED,
                Json(json!({
                    "status": "UNAUTHORIZED",
                    "message": "Missing or invalid X-Internal-API-Key",
                    "trace_id": trace_id,
                })),
            )
                .into_response()
        } else {
            next.run(req).await
        }
    };

    if let Ok(header_val) = HeaderValue::from_str(&trace_id) {
        res.headers_mut()
            .insert(HeaderName::from_static("x-trace-id"), header_val);
    }

    let elapsed_ms = start.elapsed().as_millis();
    info!(
        trace_id = %trace_id,
        method = %method,
        path = %path,
        status = res.status().as_u16(),
        elapsed_ms = elapsed_ms,
        "HTTP request handled"
    );

    res
}
