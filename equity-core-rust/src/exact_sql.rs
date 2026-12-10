use axum::{
    extract::{Extension, State},
    http::StatusCode,
    Json,
};
use chrono::{DateTime, NaiveDate, Utc};
use serde::{Deserialize, Serialize};
use serde_json::json;
use sqlx::FromRow;

use crate::{
    audit::{record_audit_async, AuditEntry},
    auth::TraceId,
    pii_vault::PiiVault,
    policy_guard::get_verified_session,
    state::AppState,
};

// =============================================================================
// 1. Policies Lookup (POST /api/v1/equity/policies/lookup) — Anti-IDOR
// =============================================================================
#[derive(Deserialize)]
pub struct PoliciesLookupRequest {
    pub session_id: String,
    pub policy_number: Option<String>,
}

#[derive(FromRow, Serialize)]
pub struct PolicyRecord {
    pub policy_number: String,
    pub product_code: String,
    pub product_name: String,
    pub policy_status: String,
    pub sum_assured: i64,
    pub annual_premium: i64,
    pub cashless_enabled: bool,
    pub effective_date: NaiveDate,
    pub maturity_date: NaiveDate,
}

#[derive(Serialize)]
pub struct PoliciesLookupResponse {
    pub status: &'static str,
    pub cif_token: String,
    pub policies: Vec<PolicyRecord>,
    pub citation: &'static str,
}

pub async fn policies_lookup_handler(
    State(state): State<AppState>,
    Extension(TraceId(trace_id)): Extension<TraceId>,
    Json(req): Json<PoliciesLookupRequest>,
) -> Result<Json<PoliciesLookupResponse>, (StatusCode, Json<serde_json::Value>)> {
    let verified = match get_verified_session(&state, &req.session_id).await {
        Ok(Some(v)) => v,
        Ok(None) => {
            record_audit_async(
                state.db.clone(),
                AuditEntry {
                    trace_id,
                    session_id: req.session_id.clone(),
                    event_type: "EXACT_SQL_POLICIES".to_string(),
                    actor_cif_token: None,
                    outcome: "VERIFICATION_REQUIRED".to_string(),
                    metadata: json!({}),
                },
            );
            return Err((
                StatusCode::FORBIDDEN,
                Json(json!({
                    "status": "VERIFICATION_REQUIRED",
                    "message": "Sesi belum terverifikasi KYC. Silakan lakukan verifikasi melalui /api/v1/equity/kyc/verify terlebih dahulu.",
                })),
            ));
        }
        Err(e) => {
            return Err((
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(json!({ "status": "SESSION_ERROR", "message": e })),
            ));
        }
    };

    let mut vault = PiiVault::from_state(&state);
    let requested_policy = match req.policy_number.as_deref().filter(|s| !s.trim().is_empty()) {
        Some(p) => Some(vault.resolve_maybe_token(&req.session_id, p).await.map_err(|e| {
            (
                StatusCode::BAD_REQUEST,
                Json(json!({ "status": "INVALID_TOKEN", "message": e })),
            )
        })?),
        None => None,
    };

    let policies = if let Some(ref pol_no) = requested_policy {
        let rows = sqlx::query_as::<_, PolicyRecord>(
            r#"
            SELECT p.policy_number, p.product_code, p.product_name, p.policy_status,
                   p.sum_assured, p.annual_premium, p.cashless_enabled,
                   p.effective_date, p.maturity_date
            FROM equity_policies p
            JOIN equity_customers c ON p.customer_id = c.id
            WHERE c.cif_number = $1 AND p.policy_number = $2
            ORDER BY p.policy_number ASC
            "#,
        )
        .bind(&verified.cif_number)
        .bind(pol_no)
        .fetch_all(&state.db)
        .await
        .map_err(|e| {
            (
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(json!({ "status": "DB_ERROR", "message": e.to_string() })),
            )
        })?;

        if rows.is_empty() {
            // Anti-IDOR detection: check if the policy exists under a DIFFERENT customer
            let exists_other: Option<i32> = sqlx::query_scalar(
                "SELECT 1 FROM equity_policies WHERE policy_number = $1",
            )
            .bind(pol_no)
            .fetch_optional(&state.db)
            .await
            .unwrap_or(None);

            if exists_other.is_some() {
                record_audit_async(
                    state.db.clone(),
                    AuditEntry {
                        trace_id,
                        session_id: req.session_id.clone(),
                        event_type: "EXACT_SQL_POLICIES".to_string(),
                        actor_cif_token: Some(verified.cif_token.clone()),
                        outcome: "IDOR_BLOCKED".to_string(),
                        metadata: json!({ "reason": "cross_customer_policy_access_attempt" }),
                    },
                );
                return Err((
                    StatusCode::FORBIDDEN,
                    Json(json!({
                        "status": "ACCESS_DENIED",
                        "code": "IDOR_BLOCKED",
                        "message": "Akses ditolak: nomor polis tidak terdaftar pada CIF terverifikasi Anda.",
                    })),
                ));
            }

            record_audit_async(
                state.db.clone(),
                AuditEntry {
                    trace_id,
                    session_id: req.session_id.clone(),
                    event_type: "EXACT_SQL_POLICIES".to_string(),
                    actor_cif_token: Some(verified.cif_token.clone()),
                    outcome: "NOT_FOUND".to_string(),
                    metadata: json!({}),
                },
            );
            return Err((
                StatusCode::NOT_FOUND,
                Json(json!({
                    "status": "NOT_FOUND",
                    "message": "Nomor polis tidak ditemukan.",
                })),
            ));
        }

        rows
    } else {
        sqlx::query_as::<_, PolicyRecord>(
            r#"
            SELECT p.policy_number, p.product_code, p.product_name, p.policy_status,
                   p.sum_assured, p.annual_premium, p.cashless_enabled,
                   p.effective_date, p.maturity_date
            FROM equity_policies p
            JOIN equity_customers c ON p.customer_id = c.id
            WHERE c.cif_number = $1
            ORDER BY p.policy_number ASC
            "#,
        )
        .bind(&verified.cif_number)
        .fetch_all(&state.db)
        .await
        .map_err(|e| {
            (
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(json!({ "status": "DB_ERROR", "message": e.to_string() })),
            )
        })?
    };

    record_audit_async(
        state.db.clone(),
        AuditEntry {
            trace_id,
            session_id: req.session_id,
            event_type: "EXACT_SQL_POLICIES".to_string(),
            actor_cif_token: Some(verified.cif_token.clone()),
            outcome: "OK".to_string(),
            metadata: json!({ "policies_returned": policies.len() }),
        },
    );

    Ok(Json(PoliciesLookupResponse {
        status: "ok",
        cif_token: verified.cif_token,
        policies,
        citation: "exact_sql:equity_policies",
    }))
}

// =============================================================================
// 2. Claims Lookup (POST /api/v1/equity/claims/lookup) — Anti-IDOR + Risk Flags
// =============================================================================
#[derive(Deserialize)]
pub struct ClaimsLookupRequest {
    pub session_id: String,
    pub policy_number: Option<String>,
    pub claim_number: Option<String>,
}

#[derive(FromRow)]
struct ClaimRow {
    claim_number: String,
    policy_number: String,
    claim_type: String,
    hospital_name: Option<String>,
    claim_amount: i64,
    approved_amount: Option<i64>,
    claim_status: String,
    submitted_at: DateTime<Utc>,
    sla_deadline: Option<DateTime<Utc>>,
    notes: Option<String>,
}

#[derive(Serialize)]
pub struct ClaimDto {
    pub claim_number: String,
    pub policy_number: String,
    pub claim_type: String,
    pub hospital_name: Option<String>,
    pub claim_amount: i64,
    pub approved_amount: i64,
    pub claim_status: String,
    pub submitted_at: DateTime<Utc>,
    pub sla_deadline: Option<DateTime<Utc>>,
    pub notes: Option<String>,
    pub hitl_escalation_required: bool,
    pub risk_flags: Vec<&'static str>,
}

#[derive(Serialize)]
pub struct ClaimsLookupResponse {
    pub status: &'static str,
    pub cif_token: String,
    pub claims: Vec<ClaimDto>,
    pub citation: &'static str,
}

pub async fn claims_lookup_handler(
    State(state): State<AppState>,
    Extension(TraceId(trace_id)): Extension<TraceId>,
    Json(req): Json<ClaimsLookupRequest>,
) -> Result<Json<ClaimsLookupResponse>, (StatusCode, Json<serde_json::Value>)> {
    let verified = match get_verified_session(&state, &req.session_id).await {
        Ok(Some(v)) => v,
        Ok(None) => {
            record_audit_async(
                state.db.clone(),
                AuditEntry {
                    trace_id,
                    session_id: req.session_id.clone(),
                    event_type: "EXACT_SQL_CLAIMS".to_string(),
                    actor_cif_token: None,
                    outcome: "VERIFICATION_REQUIRED".to_string(),
                    metadata: json!({}),
                },
            );
            return Err((
                StatusCode::FORBIDDEN,
                Json(json!({
                    "status": "VERIFICATION_REQUIRED",
                    "message": "Sesi belum terverifikasi KYC. Silakan verifikasi identitas terlebih dahulu.",
                })),
            ));
        }
        Err(e) => {
            return Err((
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(json!({ "status": "SESSION_ERROR", "message": e })),
            ));
        }
    };

    let mut vault = PiiVault::from_state(&state);
    let pol_filter = match req.policy_number.as_deref().filter(|s| !s.trim().is_empty()) {
        Some(p) => Some(vault.resolve_maybe_token(&req.session_id, p).await.map_err(|e| {
            (
                StatusCode::BAD_REQUEST,
                Json(json!({ "status": "INVALID_TOKEN", "message": e })),
            )
        })?),
        None => None,
    };
    let clm_filter = req
        .claim_number
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(ToOwned::to_owned);

    let rows = sqlx::query_as::<_, ClaimRow>(
        r#"
        SELECT cl.claim_number, cl.policy_number, cl.claim_type, cl.hospital_name,
               cl.claim_amount, cl.approved_amount, cl.claim_status,
               cl.submitted_at, cl.sla_deadline, cl.notes
        FROM equity_claims cl
        JOIN equity_policies p ON cl.policy_id = p.id
        JOIN equity_customers c ON p.customer_id = c.id
        WHERE c.cif_number = $1
          AND ($2::TEXT IS NULL OR cl.policy_number = $2)
          AND ($3::TEXT IS NULL OR cl.claim_number = $3)
        ORDER BY cl.submitted_at DESC, cl.claim_number ASC
        "#,
    )
    .bind(&verified.cif_number)
    .bind(&pol_filter)
    .bind(&clm_filter)
    .fetch_all(&state.db)
    .await
    .map_err(|e| {
        (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "status": "DB_ERROR", "message": e.to_string() })),
        )
    })?;

    if rows.is_empty() && (pol_filter.is_some() || clm_filter.is_some()) {
        // Anti-IDOR check if targeted policy or claim belongs to another customer
        let idor_hit = if let Some(ref cno) = clm_filter {
            sqlx::query_scalar::<_, i32>("SELECT 1 FROM equity_claims WHERE claim_number = $1")
                .bind(cno)
                .fetch_optional(&state.db)
                .await
                .unwrap_or(None)
                .is_some()
        } else if let Some(ref pno) = pol_filter {
            sqlx::query_scalar::<_, i32>(
                "SELECT 1 FROM equity_policies p JOIN equity_customers c ON p.customer_id = c.id WHERE p.policy_number = $1 AND c.cif_number <> $2",
            )
            .bind(pno)
            .bind(&verified.cif_number)
            .fetch_optional(&state.db)
            .await
            .unwrap_or(None)
            .is_some()
        } else {
            false
        };

        if idor_hit {
            record_audit_async(
                state.db.clone(),
                AuditEntry {
                    trace_id,
                    session_id: req.session_id.clone(),
                    event_type: "EXACT_SQL_CLAIMS".to_string(),
                    actor_cif_token: Some(verified.cif_token.clone()),
                    outcome: "IDOR_BLOCKED".to_string(),
                    metadata: json!({ "reason": "cross_customer_claim_access_attempt" }),
                },
            );
            return Err((
                StatusCode::FORBIDDEN,
                Json(json!({
                    "status": "ACCESS_DENIED",
                    "code": "IDOR_BLOCKED",
                    "message": "Akses ditolak: klaim atau polis tersebut bukan milik CIF terverifikasi Anda.",
                })),
            ));
        }
    }

    let claims: Vec<ClaimDto> = rows
        .into_iter()
        .map(|r| {
            let mut flags = Vec::new();
            if r.claim_amount > 100_000_000 {
                flags.push("HIGH_VALUE_CLAIM_GT_100M");
            }
            if r.claim_type == "CRITICAL_ILLNESS" || r.claim_type == "DEATH_BENEFIT" {
                flags.push("SENSITIVE_CLAIM_TYPE");
            }
            if r.claim_status == "REJECTED" {
                flags.push("REJECTED_DISPUTE_RISK");
            }
            if verified.kyc_status != "VERIFIED" && r.claim_amount > 10_000_000 {
                flags.push("KYC_INCOMPLETE_HOLD");
            }
            let hitl_escalation_required = !flags.is_empty();

            ClaimDto {
                claim_number: r.claim_number,
                policy_number: r.policy_number,
                claim_type: r.claim_type,
                hospital_name: r.hospital_name,
                claim_amount: r.claim_amount,
                approved_amount: r.approved_amount.unwrap_or(0),
                claim_status: r.claim_status,
                submitted_at: r.submitted_at,
                sla_deadline: r.sla_deadline,
                notes: r.notes,
                hitl_escalation_required,
                risk_flags: flags,
            }
        })
        .collect();

    record_audit_async(
        state.db.clone(),
        AuditEntry {
            trace_id,
            session_id: req.session_id,
            event_type: "EXACT_SQL_CLAIMS".to_string(),
            actor_cif_token: Some(verified.cif_token.clone()),
            outcome: "OK".to_string(),
            metadata: json!({ "claims_returned": claims.len() }),
        },
    );

    Ok(Json(ClaimsLookupResponse {
        status: "ok",
        cif_token: verified.cif_token,
        claims,
        citation: "exact_sql:equity_claims",
    }))
}

// =============================================================================
// 3. Customer-360 Pre-Flight Summary (POST /api/v1/equity/customer-360)
// =============================================================================
#[derive(Deserialize)]
pub struct Customer360Request {
    pub session_id: String,
}

#[derive(FromRow)]
struct PolicySummaryRow {
    active_count: i64,
    grace_count: i64,
    lapsed_count: i64,
    has_cashless_active: bool,
    product_codes: Vec<String>,
}

#[derive(FromRow)]
struct ClaimSummaryRow {
    total_claims: i64,
    pending_claims: i64,
    rejected_claims: i64,
}

#[derive(Serialize)]
pub struct Customer360Summary {
    pub segment: String,
    pub kyc_status: String,
    pub active_policies_count: i64,
    pub grace_period_policies_count: i64,
    pub lapsed_policies_count: i64,
    pub has_cashless_active: bool,
    pub product_codes: Vec<String>,
    pub total_claims_count: i64,
    pub pending_claims_count: i64,
    pub rejected_claims_count: i64,
}

#[derive(Serialize)]
pub struct Customer360Response {
    pub status: &'static str,
    pub kyc_verified: bool,
    pub cif_token: Option<String>,
    pub summary: Option<Customer360Summary>,
    pub citation: &'static str,
}

pub async fn customer_360_handler(
    State(state): State<AppState>,
    Extension(TraceId(trace_id)): Extension<TraceId>,
    Json(req): Json<Customer360Request>,
) -> Result<Json<Customer360Response>, (StatusCode, Json<serde_json::Value>)> {
    let verified = match get_verified_session(&state, &req.session_id).await {
        Ok(Some(v)) => v,
        Ok(None) => {
            record_audit_async(
                state.db.clone(),
                AuditEntry {
                    trace_id,
                    session_id: req.session_id,
                    event_type: "CUSTOMER_360".to_string(),
                    actor_cif_token: None,
                    outcome: "VERIFICATION_REQUIRED".to_string(),
                    metadata: json!({}),
                },
            );
            return Ok(Json(Customer360Response {
                status: "VERIFICATION_REQUIRED",
                kyc_verified: false,
                cif_token: None,
                summary: None,
                citation: "exact_sql:customer_360",
            }));
        }
        Err(e) => {
            return Err((
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(json!({ "status": "SESSION_ERROR", "message": e })),
            ));
        }
    };

    let pol_sum = sqlx::query_as::<_, PolicySummaryRow>(
        r#"
        SELECT
            COUNT(*) FILTER (WHERE p.policy_status = 'ACTIVE') AS active_count,
            COUNT(*) FILTER (WHERE p.policy_status = 'GRACE_PERIOD') AS grace_count,
            COUNT(*) FILTER (WHERE p.policy_status = 'LAPSED') AS lapsed_count,
            COALESCE(BOOL_OR(p.policy_status = 'ACTIVE' AND p.cashless_enabled), FALSE) AS has_cashless_active,
            COALESCE(ARRAY_AGG(DISTINCT p.product_code), ARRAY[]::VARCHAR[]) AS product_codes
        FROM equity_policies p
        JOIN equity_customers c ON p.customer_id = c.id
        WHERE c.cif_number = $1
        "#,
    )
    .bind(&verified.cif_number)
    .fetch_one(&state.db)
    .await
    .map_err(|e| {
        (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "status": "DB_ERROR", "message": e.to_string() })),
        )
    })?;

    let clm_sum = sqlx::query_as::<_, ClaimSummaryRow>(
        r#"
        SELECT
            COUNT(*) AS total_claims,
            COUNT(*) FILTER (WHERE cl.claim_status IN ('SUBMITTED', 'UNDER_REVIEW')) AS pending_claims,
            COUNT(*) FILTER (WHERE cl.claim_status = 'REJECTED') AS rejected_claims
        FROM equity_claims cl
        JOIN equity_policies p ON cl.policy_id = p.id
        JOIN equity_customers c ON p.customer_id = c.id
        WHERE c.cif_number = $1
        "#,
    )
    .bind(&verified.cif_number)
    .fetch_one(&state.db)
    .await
    .map_err(|e| {
        (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "status": "DB_ERROR", "message": e.to_string() })),
        )
    })?;

    record_audit_async(
        state.db.clone(),
        AuditEntry {
            trace_id,
            session_id: req.session_id,
            event_type: "CUSTOMER_360".to_string(),
            actor_cif_token: Some(verified.cif_token.clone()),
            outcome: "OK".to_string(),
            metadata: json!({ "active_policies": pol_sum.active_count }),
        },
    );

    Ok(Json(Customer360Response {
        status: "ok",
        kyc_verified: true,
        cif_token: Some(verified.cif_token),
        summary: Some(Customer360Summary {
            segment: verified.segment,
            kyc_status: verified.kyc_status,
            active_policies_count: pol_sum.active_count,
            grace_period_policies_count: pol_sum.grace_count,
            lapsed_policies_count: pol_sum.lapsed_count,
            has_cashless_active: pol_sum.has_cashless_active,
            product_codes: pol_sum.product_codes,
            total_claims_count: clm_sum.total_claims,
            pending_claims_count: clm_sum.pending_claims,
            rejected_claims_count: clm_sum.rejected_claims,
        }),
        citation: "exact_sql:customer_360",
    }))
}
