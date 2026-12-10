use serde_json::Value;
use sqlx::PgPool;
use tracing::error;

#[derive(Debug, Clone)]
pub struct AuditEntry {
    pub trace_id: String,
    pub session_id: String,
    pub event_type: String,
    pub actor_cif_token: Option<String>,
    pub outcome: String,
    pub metadata: Value,
}

/// Ensures `ai_audit_traces` exists even on existing Phase 0 PostgreSQL volumes.
pub async fn ensure_audit_table(db: &PgPool) -> Result<(), sqlx::Error> {
    sqlx::query(
        r#"
        CREATE TABLE IF NOT EXISTS ai_audit_traces (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            trace_id        VARCHAR(100) NOT NULL,
            session_id      VARCHAR(100) NOT NULL,
            event_type      VARCHAR(60) NOT NULL,
            actor_cif_token VARCHAR(64),
            outcome         VARCHAR(40) NOT NULL,
            metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        "#,
    )
    .execute(db)
    .await?;

    sqlx::query(
        "CREATE INDEX IF NOT EXISTS idx_ai_audit_traces_trace_id ON ai_audit_traces (trace_id)",
    )
    .execute(db)
    .await?;

    sqlx::query(
        "CREATE INDEX IF NOT EXISTS idx_ai_audit_traces_session_id ON ai_audit_traces (session_id)",
    )
    .execute(db)
    .await?;

    Ok(())
}

/// Fire-and-forget asynchronous insert into `ai_audit_traces`.
/// NEVER pass raw PII in `actor_cif_token` or `metadata`.
pub fn record_audit_async(db: PgPool, entry: AuditEntry) {
    tokio::spawn(async move {
        let res = sqlx::query(
            r#"
            INSERT INTO ai_audit_traces (trace_id, session_id, event_type, actor_cif_token, outcome, metadata)
            VALUES ($1, $2, $3, $4, $5, $6)
            "#,
        )
        .bind(&entry.trace_id)
        .bind(&entry.session_id)
        .bind(&entry.event_type)
        .bind(&entry.actor_cif_token)
        .bind(&entry.outcome)
        .bind(&entry.metadata)
        .execute(&db)
        .await;

        if let Err(err) = res {
            error!(
                trace_id = %entry.trace_id,
                event_type = %entry.event_type,
                "Failed to write ai_audit_traces row: {}",
                err
            );
        }
    });
}
