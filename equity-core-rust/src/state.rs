use redis::aio::ConnectionManager;
use sqlx::PgPool;

#[derive(Clone)]
pub struct AppState {
    pub db: PgPool,
    pub redis: ConnectionManager,
    pub http: reqwest::Client,
    pub ai_engine_url: String,
    pub sociocrawler_base_url: String,
    pub internal_api_key: String,
    pub pii_vault_key: [u8; 32],
    pub pii_vault_ttl_secs: u64,
}

/// Parse a 64-hex-character AES-256 key into a 32-byte array.
pub fn parse_vault_key(hex_key: &str) -> Result<[u8; 32], String> {
    let bytes = hex::decode(hex_key.trim())
        .map_err(|e| format!("PII_VAULT_KEY must be valid hex (64 chars): {e}"))?;
    if bytes.len() != 32 {
        return Err(format!(
            "PII_VAULT_KEY must decode to exactly 32 bytes (256-bit), got {} bytes",
            bytes.len()
        ));
    }
    let mut key = [0u8; 32];
    key.copy_from_slice(&bytes);
    Ok(key)
}
