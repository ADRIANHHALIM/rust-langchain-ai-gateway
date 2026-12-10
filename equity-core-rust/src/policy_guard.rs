use axum::{
    extract::{Extension, State},
    http::StatusCode,
    Json,
};
use chrono::{DateTime, Utc};
use redis::AsyncCommands;
use serde::{Deserialize, Serialize};
use serde_json::json;
use sqlx::FromRow;
use uuid::Uuid;

use crate::{
    audit::{record_audit_async, AuditEntry},
    auth::TraceId,
    pii_vault::{decrypt_bytes, encrypt_bytes, normalize_cif, normalize_phone, PiiVault},
    state::AppState,
};

const MAX_KYC_FAILURES: i64 = 3;
const KYC_SESSION_TTL_SECS: u64 = 1800; // 30 minutes

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct VerifiedSession {
    pub customer_id: Uuid,
    pub cif_number: String,
    pub cif_token: String,
    pub segment: String,
    pub kyc_status: String,
    pub verified_at: DateTime<Utc>,
}

#[derive(Deserialize)]
pub struct KycVerifyRequest {
    pub session_id: String,
    pub nik: Option<String>,
    pub cif_number: Option<String>,
    pub phone_number: Option<String>,
    pub email: Option<String>,
}

#[derive(Serialize)]
pub struct KycVerifyResponse {
    pub status: &'static str,
    pub session_id: String,
    pub cif_token: String,
    pub segment: String,
    pub kyc_status: String,
    pub ttl_seconds: u64,
}

#[derive(FromRow)]
struct CustomerAuthRow {
    id: Uuid,
    cif_number: String,
    nik: String,
    phone_number: Option<String>,
    email: Option<String>,
    segment: String,
    kyc_status: String,
}

fn kyc_verified_key(session_id: &str) -> String {
    format!("kyc:verified:{session_id}")
}

fn kyc_fail_key(session_id: &str) -> String {
    format!("kyc:fail:{session_id}")
}

/// Retrieve and decrypt the verified KYC session from Redis (with sliding 30m TTL).
pub async fn get_verified_session(
    state: &AppState,
    session_id: &str,
) -> Result<Option<VerifiedSession>, String> {
    let mut redis = state.redis.clone();
    let rkey = kyc_verified_key(session_id);
    let stored: Option<String> = redis
        .get(&rkey)
        .await
        .map_err(|e| format!("Redis GET kyc session failed: {e}"))?;

    match stored {
        Some(enc) => {
            let _: Result<(), _> = redis.expire(&rkey, KYC_SESSION_TTL_SECS as i64).await;
            let plain = decrypt_bytes(&state.pii_vault_key, &enc)?;
            let sess: VerifiedSession = serde_json::from_slice(&plain)
                .map_err(|e| format!("Failed to deserialize VerifiedSession: {e}"))?;
            Ok(Some(sess))
        }
        None => Ok(None),
    }
}

async fn record_kyc_failure(
    state: &AppState,
    session_id: &str,
    trace_id: &str,
    reason: &str,
) -> (StatusCode, Json<serde_json::Value>) {
    let mut redis = state.redis.clone();
    let fkey = kyc_fail_key(session_id);
    let fails: i64 = redis.incr(&fkey, 1).await.unwrap_or(1);
    let _: Result<(), _> = redis.expire(&fkey, KYC_SESSION_TTL_SECS as i64).await;

    if fails >= MAX_KYC_FAILURES {
        record_audit_async(
            state.db.clone(),
            AuditEntry {
                trace_id: trace_id.to_string(),
                session_id: session_id.to_string(),
                event_type: "KYC_VERIFY".to_string(),
                actor_cif_token: None,
                outcome: "KYC_LOCKED".to_string(),
                metadata: json!({ "fail_count": fails, "reason": reason }),
            },
        );
        return (
            StatusCode::LOCKED,
            Json(json!({
                "status": "KYC_LOCKED",
                "message": "Verifikasi KYC dikunci setelah 3x percobaan gagal. Silakan hubungi Agent HITL.",
                "fail_count": fails,
            })),
        );
    }

    record_audit_async(
        state.db.clone(),
        AuditEntry {
            trace_id: trace_id.to_string(),
            session_id: session_id.to_string(),
            event_type: "KYC_VERIFY".to_string(),
            actor_cif_token: None,
            outcome: "KYC_FAILED".to_string(),
            metadata: json!({ "fail_count": fails, "reason": reason }),
        },
    );

    (
        StatusCode::UNAUTHORIZED,
        Json(json!({
            "status": "KYC_FAILED",
            "message": "Data verifikasi tidak cocok. Mohon periksa kembali identitas Anda.",
            "attempts_remaining": MAX_KYC_FAILURES - fails,
        })),
    )
}

/// POST /api/v1/equity/kyc/verify
/// Supports both raw inputs and `<PII_...>` tokens (detokenized internally in RAM only).
pub async fn kyc_verify_handler(
    State(state): State<AppState>,
    Extension(TraceId(trace_id)): Extension<TraceId>,
    Json(req): Json<KycVerifyRequest>,
) -> Result<Json<KycVerifyResponse>, (StatusCode, Json<serde_json::Value>)> {
    if req.session_id.trim().is_empty() {
        return Err((
            StatusCode::BAD_REQUEST,
            Json(json!({ "status": "BAD_REQUEST", "message": "session_id is required" })),
        ));
    }

    // 1. Check rate-limit lockout
    let mut redis = state.redis.clone();
    let existing_fails: i64 = redis.get(kyc_fail_key(&req.session_id)).await.unwrap_or(0);
    if existing_fails >= MAX_KYC_FAILURES {
        record_audit_async(
            state.db.clone(),
            AuditEntry {
                trace_id,
                session_id: req.session_id.clone(),
                event_type: "KYC_VERIFY".to_string(),
                actor_cif_token: None,
                outcome: "KYC_LOCKED".to_string(),
                metadata: json!({ "fail_count": existing_fails }),
            },
        );
        return Err((
            StatusCode::LOCKED,
            Json(json!({
                "status": "KYC_LOCKED",
                "message": "Sesi verifikasi sedang terkunci (3x gagal). Silakan eskalasi ke Agent HITL.",
            })),
        ));
    }

    // 2. Resolve any <PII_...> tokens strictly in RAM
    let mut vault = PiiVault::from_state(&state);

    let raw_nik = match req.nik.as_deref().filter(|s| !s.trim().is_empty()) {
        Some(v) => Some(vault.resolve_maybe_token(&req.session_id, v).await.map_err(|_| {
            (
                StatusCode::BAD_REQUEST,
                Json(json!({ "status": "INVALID_TOKEN", "message": "Token NIK tidak valid atau kedaluwarsa" })),
            )
        })?),
        None => None,
    };

    let raw_cif = match req.cif_number.as_deref().filter(|s| !s.trim().is_empty()) {
        Some(v) => {
            let resolved = vault.resolve_maybe_token(&req.session_id, v).await.map_err(|_| {
                (
                    StatusCode::BAD_REQUEST,
                    Json(json!({ "status": "INVALID_TOKEN", "message": "Token CIF tidak valid atau kedaluwarsa" })),
                )
            })?;
            Some(normalize_cif(&resolved))
        }
        None => None,
    };

    let raw_phone = match req.phone_number.as_deref().filter(|s| !s.trim().is_empty()) {
        Some(v) => {
            let resolved = vault.resolve_maybe_token(&req.session_id, v).await.map_err(|_| {
                (
                    StatusCode::BAD_REQUEST,
                    Json(json!({ "status": "INVALID_TOKEN", "message": "Token HP tidak valid atau kedaluwarsa" })),
                )
            })?;
            Some(normalize_phone(&resolved))
        }
        None => None,
    };

    let raw_email = match req.email.as_deref().filter(|s| !s.trim().is_empty()) {
        Some(v) => Some(vault.resolve_maybe_token(&req.session_id, v).await.map_err(|_| {
            (
                StatusCode::BAD_REQUEST,
                Json(json!({ "status": "INVALID_TOKEN", "message": "Token Email tidak valid atau kedaluwarsa" })),
            )
        })?),
        None => None,
    };

    // Enforce 2-factor KYC: at least 1 primary ID (NIK or CIF) AND at least 2 total factors
    let factors_count = usize::from(raw_nik.is_some())
        + usize::from(raw_cif.is_some())
        + usize::from(raw_phone.is_some())
        + usize::from(raw_email.is_some());

    if (raw_nik.is_none() && raw_cif.is_none()) || factors_count < 2 {
        return Err((
            StatusCode::BAD_REQUEST,
            Json(json!({
                "status": "INSUFFICIENT_FACTORS",
                "message": "KYC membutuhkan minimal 2 faktor (NIK atau CIF + No. HP / Email / faktor kedua).",
            })),
        ));
    }

    // 3. Lookup customer in PostgreSQL via parameterized query
    let customer_opt = if let Some(ref nik) = raw_nik {
        sqlx::query_as::<_, CustomerAuthRow>(
            r#"
            SELECT id, cif_number, nik, phone_number, email, segment, kyc_status
            FROM equity_customers
            WHERE nik = $1
            "#,
        )
        .bind(nik)
        .fetch_optional(&state.db)
        .await
    } else {
        sqlx::query_as::<_, CustomerAuthRow>(
            r#"
            SELECT id, cif_number, nik, phone_number, email, segment, kyc_status
            FROM equity_customers
            WHERE UPPER(cif_number) = $1
            "#,
        )
        .bind(raw_cif.as_deref().unwrap_or(""))
        .fetch_optional(&state.db)
        .await
    }
    .map_err(|e| {
        (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "status": "DB_ERROR", "message": format!("Database error: {e}") })),
        )
    })?;

    let customer = match customer_opt {
        Some(c) => c,
        None => {
            return Err(record_kyc_failure(&state, &req.session_id, &trace_id, "customer_not_found").await);
        }
    };

    // 4. Verify all provided factors against the DB record
    if let Some(ref nik) = raw_nik {
        if customer.nik != *nik {
            return Err(record_kyc_failure(&state, &req.session_id, &trace_id, "nik_mismatch").await);
        }
    }
    if let Some(ref cif) = raw_cif {
        if normalize_cif(&customer.cif_number) != *cif {
            return Err(record_kyc_failure(&state, &req.session_id, &trace_id, "cif_mismatch").await);
        }
    }
    if let Some(ref phone) = raw_phone {
        let db_phone = customer
            .phone_number
            .as_deref()
            .map(normalize_phone)
            .unwrap_or_default();
        if db_phone != *phone {
            return Err(record_kyc_failure(&state, &req.session_id, &trace_id, "phone_mismatch").await);
        }
    }
    if let Some(ref email) = raw_email {
        let db_email = customer.email.as_deref().unwrap_or("");
        if !db_email.eq_ignore_ascii_case(email) {
            return Err(record_kyc_failure(&state, &req.session_id, &trace_id, "email_mismatch").await);
        }
    }

    // 5. Success: tokenize CIF, store encrypted VerifiedSession in Redis (30m TTL), clear fail counter
    let cif_token = vault
        .ensure_token_for_raw(&req.session_id, "CIF", &customer.cif_number)
        .await
        .map_err(|e| {
            (
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(json!({ "status": "VAULT_ERROR", "message": e })),
            )
        })?;

    let verified = VerifiedSession {
        customer_id: customer.id,
        cif_number: customer.cif_number,
        cif_token: cif_token.clone(),
        segment: customer.segment.clone(),
        kyc_status: customer.kyc_status.clone(),
        verified_at: Utc::now(),
    };

    let plain = serde_json::to_vec(&verified).map_err(|e| {
        (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "status": "SERIALIZE_ERROR", "message": e.to_string() })),
        )
    })?;
    let encrypted = encrypt_bytes(&state.pii_vault_key, &plain).map_err(|e| {
        (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "status": "CRYPTO_ERROR", "message": e })),
        )
    })?;

    let _: () = redis
        .set_ex(kyc_verified_key(&req.session_id), encrypted, KYC_SESSION_TTL_SECS)
        .await
        .map_err(|e| {
            (
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(json!({ "status": "REDIS_ERROR", "message": e.to_string() })),
            )
        })?;
    let _: Result<(), _> = redis.del(kyc_fail_key(&req.session_id)).await;

    record_audit_async(
        state.db.clone(),
        AuditEntry {
            trace_id,
            session_id: req.session_id.clone(),
            event_type: "KYC_VERIFY".to_string(),
            actor_cif_token: Some(cif_token.clone()),
            outcome: "OK".to_string(),
            metadata: json!({
                "segment": customer.segment,
                "kyc_status": customer.kyc_status,
            }),
        },
    );

    Ok(Json(KycVerifyResponse {
        status: "VERIFIED",
        session_id: req.session_id,
        cif_token,
        segment: customer.segment,
        kyc_status: customer.kyc_status,
        ttl_seconds: KYC_SESSION_TTL_SECS,
    }))
}
