use aes_gcm::{
    aead::{Aead, AeadCore, KeyInit, OsRng},
    Aes256Gcm, Key, Nonce,
};
use axum::{
    extract::{Extension, State},
    http::StatusCode,
    Json,
};
use base64::{engine::general_purpose::STANDARD as B64, Engine as _};
use redis::{aio::ConnectionManager, AsyncCommands};
use regex::Regex;
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::{collections::HashMap, sync::OnceLock};

use crate::{
    audit::{record_audit_async, AuditEntry},
    auth::TraceId,
    state::AppState,
};

static EMAIL_RE: OnceLock<Regex> = OnceLock::new();
static POLICY_RE: OnceLock<Regex> = OnceLock::new();
static CIF_RE: OnceLock<Regex> = OnceLock::new();
static NIK_RE: OnceLock<Regex> = OnceLock::new();
static ACCOUNT_RE: OnceLock<Regex> = OnceLock::new();
static PHONE_RE: OnceLock<Regex> = OnceLock::new();
static TOKEN_RE: OnceLock<Regex> = OnceLock::new();

fn email_re() -> &'static Regex {
    EMAIL_RE.get_or_init(|| {
        Regex::new(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b").expect("valid email regex")
    })
}

fn policy_re() -> &'static Regex {
    POLICY_RE.get_or_init(|| {
        Regex::new(r"\bPOL-[A-Z]{2,6}-\d{4}-\d{3,6}\b").expect("valid policy regex")
    })
}

fn cif_re() -> &'static Regex {
    CIF_RE.get_or_init(|| Regex::new(r"\bCIF-[A-Z]{2,6}-\d{4,10}\b").expect("valid cif regex"))
}

fn nik_re() -> &'static Regex {
    NIK_RE.get_or_init(|| Regex::new(r"\b\d{16}\b").expect("valid nik regex"))
}

fn account_re() -> &'static Regex {
    ACCOUNT_RE.get_or_init(|| {
        Regex::new(r"(?i)\b(?:no\.?\s*rek(?:ening)?|norek|rekening|account(?:\s*no\.?)?|acct)\s*[:#-]?\s*(\d{8,15})\b")
            .expect("valid account regex")
    })
}

fn phone_re() -> &'static Regex {
    PHONE_RE.get_or_init(|| {
        Regex::new(r"(?:\+62|62|0)8\d{1,3}[\s-]?\d{3,4}[\s-]?\d{3,5}\b").expect("valid phone regex")
    })
}

fn token_re() -> &'static Regex {
    TOKEN_RE.get_or_init(|| {
        Regex::new(r"<PII_[A-Z]+_\d{2,}>").expect("valid pii token regex")
    })
}

/// Normalize Indonesian mobile phone formats (`0812-3456-7890`, `62812...`, `+62 812...`) to `+628...`.
pub fn normalize_phone(raw: &str) -> String {
    let cleaned: String = raw
        .chars()
        .filter(|c| c.is_ascii_digit() || *c == '+')
        .collect();
    if let Some(rest) = cleaned.strip_prefix("08") {
        format!("+628{rest}")
    } else if let Some(rest) = cleaned.strip_prefix("628") {
        format!("+628{rest}")
    } else if cleaned.starts_with("+628") {
        cleaned
    } else {
        cleaned
    }
}

/// Normalize CIF identifier (strip spaces, uppercase).
pub fn normalize_cif(raw: &str) -> String {
    raw.chars()
        .filter(|c| !c.is_whitespace())
        .collect::<String>()
        .to_ascii_uppercase()
}

/// Encrypt bytes with AES-256-GCM (random 96-bit nonce prepended, base64-encoded).
pub fn encrypt_bytes(key_bytes: &[u8; 32], plaintext: &[u8]) -> Result<String, String> {
    let key = Key::<Aes256Gcm>::from_slice(key_bytes);
    let cipher = Aes256Gcm::new(key);
    let nonce = Aes256Gcm::generate_nonce(&mut OsRng);
    let ciphertext = cipher
        .encrypt(&nonce, plaintext)
        .map_err(|e| format!("AES-256-GCM encryption failed: {e}"))?;

    let mut combined = Vec::with_capacity(12 + ciphertext.len());
    combined.extend_from_slice(nonce.as_slice());
    combined.extend_from_slice(&ciphertext);
    Ok(B64.encode(combined))
}

/// Decrypt AES-256-GCM base64 payload (12-byte nonce + ciphertext).
pub fn decrypt_bytes(key_bytes: &[u8; 32], encoded: &str) -> Result<Vec<u8>, String> {
    let raw = B64
        .decode(encoded.trim())
        .map_err(|e| format!("Invalid base64 vault payload: {e}"))?;
    if raw.len() < 13 {
        return Err("Corrupted vault payload (too short)".to_string());
    }
    let (nonce_bytes, ct) = raw.split_at(12);
    let key = Key::<Aes256Gcm>::from_slice(key_bytes);
    let cipher = Aes256Gcm::new(key);
    let nonce = Nonce::from_slice(nonce_bytes);
    cipher
        .decrypt(nonce, ct)
        .map_err(|e| format!("AES-256-GCM decryption failed: {e}"))
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct TokenInfo {
    pub token: String,
    pub kind: String,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct VaultMap {
    pub token_to_raw: HashMap<String, String>,
    pub raw_to_token: HashMap<String, String>,
    pub counters: HashMap<String, u32>,
}

impl VaultMap {
    pub fn get_or_insert_token(&mut self, kind: &str, raw_value: &str) -> String {
        let lookup_key = format!("{kind}:{raw_value}");
        if let Some(existing) = self.raw_to_token.get(&lookup_key) {
            return existing.clone();
        }
        let next_idx = self.counters.entry(kind.to_string()).or_insert(0);
        *next_idx += 1;
        let token = format!("<PII_{kind}_{:02}>", *next_idx);
        self.raw_to_token.insert(lookup_key, token.clone());
        self.token_to_raw.insert(token.clone(), raw_value.to_string());
        token
    }

    fn replace_by_group(
        &mut self,
        text: &str,
        re: &Regex,
        group_idx: usize,
        kind: &str,
        detected: &mut Vec<TokenInfo>,
    ) -> String {
        let mut spans: Vec<(usize, usize, String)> = Vec::new();
        for caps in re.captures_iter(text) {
            if let Some(m) = caps.get(group_idx) {
                let raw = m.as_str().to_string();
                if !raw.starts_with("<PII_") {
                    spans.push((m.start(), m.end(), raw));
                }
            }
        }
        if spans.is_empty() {
            return text.to_string();
        }

        // Assign deterministic tokens left-to-right
        let mut replacements: Vec<(usize, usize, String)> = Vec::with_capacity(spans.len());
        for (start, end, raw) in spans {
            let token = self.get_or_insert_token(kind, &raw);
            if !detected.iter().any(|t| t.token == token) {
                detected.push(TokenInfo {
                    token: token.clone(),
                    kind: kind.to_string(),
                });
            }
            replacements.push((start, end, token));
        }

        // Replace right-to-left to preserve byte offsets
        let mut out = text.to_string();
        for (start, end, token) in replacements.into_iter().rev() {
            out.replace_range(start..end, &token);
        }
        out
    }

    /// Tokenize all supported PII entities in strict priority order.
    pub fn tokenize_in_memory(&mut self, input: &str) -> (String, Vec<TokenInfo>) {
        let mut detected = Vec::new();
        let mut text = input.to_string();

        text = self.replace_by_group(&text, email_re(), 0, "EMAIL", &mut detected);
        text = self.replace_by_group(&text, policy_re(), 0, "POLICY", &mut detected);
        text = self.replace_by_group(&text, cif_re(), 0, "CIF", &mut detected);
        text = self.replace_by_group(&text, nik_re(), 0, "NIK", &mut detected);
        text = self.replace_by_group(&text, account_re(), 1, "ACCOUNT", &mut detected);
        text = self.replace_by_group(&text, phone_re(), 0, "PHONE", &mut detected);

        (text, detected)
    }

    /// Reverse-replace `<PII_...>` tokens present in `input` back to raw values.
    pub fn detokenize_in_memory(&self, input: &str) -> (String, usize) {
        let mut spans: Vec<(usize, usize, String)> = Vec::new();
        for m in token_re().find_iter(input) {
            if let Some(raw) = self.token_to_raw.get(m.as_str()) {
                spans.push((m.start(), m.end(), raw.clone()));
            }
        }
        let count = spans.len();
        if count == 0 {
            return (input.to_string(), 0);
        }
        let mut out = input.to_string();
        for (start, end, raw) in spans.into_iter().rev() {
            out.replace_range(start..end, &raw);
        }
        (out, count)
    }
}

pub struct PiiVault {
    redis: ConnectionManager,
    key: [u8; 32],
    ttl_secs: u64,
}

impl PiiVault {
    pub fn from_state(state: &AppState) -> Self {
        Self {
            redis: state.redis.clone(),
            key: state.pii_vault_key,
            ttl_secs: state.pii_vault_ttl_secs,
        }
    }

    fn vault_key(session_id: &str) -> String {
        format!("pii:vault:{session_id}")
    }

    pub async fn load_vault(&mut self, session_id: &str) -> Result<VaultMap, String> {
        let rkey = Self::vault_key(session_id);
        let stored: Option<String> = self
            .redis
            .get(&rkey)
            .await
            .map_err(|e| format!("Redis GET failed: {e}"))?;

        match stored {
            Some(enc) => {
                // Sliding TTL refresh (30 minutes)
                let _: Result<(), _> = self.redis.expire(&rkey, self.ttl_secs as i64).await;
                let plain = decrypt_bytes(&self.key, &enc)?;
                serde_json::from_slice(&plain)
                    .map_err(|e| format!("Failed to parse VaultMap JSON: {e}"))
            }
            None => Ok(VaultMap::default()),
        }
    }

    pub async fn save_vault(&mut self, session_id: &str, vault: &VaultMap) -> Result<(), String> {
        let rkey = Self::vault_key(session_id);
        let plain = serde_json::to_vec(vault)
            .map_err(|e| format!("Failed to serialize VaultMap: {e}"))?;
        let enc = encrypt_bytes(&self.key, &plain)?;
        let _: () = self
            .redis
            .set_ex(&rkey, enc, self.ttl_secs)
            .await
            .map_err(|e| format!("Redis SETEX failed: {e}"))?;
        Ok(())
    }

    /// Resolve a value that may either be raw OR a `<PII_...>` token (decrypted only in RAM).
    pub async fn resolve_maybe_token(
        &mut self,
        session_id: &str,
        value: &str,
    ) -> Result<String, String> {
        let trimmed = value.trim();
        if trimmed.starts_with("<PII_") && trimmed.ends_with('>') {
            let vault = self.load_vault(session_id).await?;
            vault
                .token_to_raw
                .get(trimmed)
                .cloned()
                .ok_or_else(|| "PII token not found or expired in session vault".to_string())
        } else {
            Ok(trimmed.to_string())
        }
    }

    /// Register a raw value into the session vault and return its deterministic token.
    pub async fn ensure_token_for_raw(
        &mut self,
        session_id: &str,
        kind: &str,
        raw_value: &str,
    ) -> Result<String, String> {
        let mut vault = self.load_vault(session_id).await?;
        let token = vault.get_or_insert_token(kind, raw_value);
        self.save_vault(session_id, &vault).await?;
        Ok(token)
    }
}

#[derive(Deserialize)]
pub struct TokenizeRequest {
    pub session_id: String,
    pub text: String,
}

#[derive(Serialize)]
pub struct TokenizeResponse {
    pub status: &'static str,
    pub session_id: String,
    pub tokenized_text: String,
    pub tokens_detected: Vec<TokenInfo>,
    pub ttl_seconds: u64,
}

#[derive(Deserialize)]
pub struct DetokenizeRequest {
    pub session_id: String,
    pub text: String,
}

#[derive(Serialize)]
pub struct DetokenizeResponse {
    pub status: &'static str,
    pub session_id: String,
    pub detokenized_text: String,
    pub replacements_count: usize,
}

pub async fn tokenize_handler(
    State(state): State<AppState>,
    Extension(TraceId(trace_id)): Extension<TraceId>,
    Json(req): Json<TokenizeRequest>,
) -> Result<Json<TokenizeResponse>, (StatusCode, Json<serde_json::Value>)> {
    if req.session_id.trim().is_empty() {
        return Err((
            StatusCode::BAD_REQUEST,
            Json(json!({ "status": "BAD_REQUEST", "message": "session_id is required" })),
        ));
    }

    let mut vault_svc = PiiVault::from_state(&state);
    let mut vault = vault_svc.load_vault(&req.session_id).await.map_err(|e| {
        (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "status": "VAULT_ERROR", "message": e })),
        )
    })?;

    let (tokenized_text, tokens_detected) = vault.tokenize_in_memory(&req.text);
    vault_svc
        .save_vault(&req.session_id, &vault)
        .await
        .map_err(|e| {
            (
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(json!({ "status": "VAULT_ERROR", "message": e })),
            )
        })?;

    record_audit_async(
        state.db.clone(),
        AuditEntry {
            trace_id,
            session_id: req.session_id.clone(),
            event_type: "PII_TOKENIZE".to_string(),
            actor_cif_token: None,
            outcome: "OK".to_string(),
            metadata: json!({ "tokens_count": tokens_detected.len() }),
        },
    );

    Ok(Json(TokenizeResponse {
        status: "ok",
        session_id: req.session_id,
        tokenized_text,
        tokens_detected,
        ttl_seconds: state.pii_vault_ttl_secs,
    }))
}

pub async fn detokenize_handler(
    State(state): State<AppState>,
    Extension(TraceId(trace_id)): Extension<TraceId>,
    Json(req): Json<DetokenizeRequest>,
) -> Result<Json<DetokenizeResponse>, (StatusCode, Json<serde_json::Value>)> {
    if req.session_id.trim().is_empty() {
        return Err((
            StatusCode::BAD_REQUEST,
            Json(json!({ "status": "BAD_REQUEST", "message": "session_id is required" })),
        ));
    }

    let mut vault_svc = PiiVault::from_state(&state);
    let vault = vault_svc.load_vault(&req.session_id).await.map_err(|e| {
        (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "status": "VAULT_ERROR", "message": e })),
        )
    })?;

    let (detokenized_text, replacements_count) = vault.detokenize_in_memory(&req.text);

    record_audit_async(
        state.db.clone(),
        AuditEntry {
            trace_id,
            session_id: req.session_id.clone(),
            event_type: "PII_DETOKENIZE".to_string(),
            actor_cif_token: None,
            outcome: "OK".to_string(),
            metadata: json!({ "replacements_count": replacements_count }),
        },
    );

    Ok(Json(DetokenizeResponse {
        status: "ok",
        session_id: req.session_id,
        detokenized_text,
        replacements_count,
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_roundtrip_tokenize_detokenize_all_pii_types() {
        let mut vault = VaultMap::default();
        let original = "Halo, NIK saya 3174011205880001 (ulang 3174011205880001), CIF CIF-EQ-000101, polis POL-EQ-2026-0001, No. Rekening: 123456789012, HP +6281200001001 / 0812-0000-1002, email adrian.halim@example.test.";

        let (tokenized, tokens) = vault.tokenize_in_memory(original);

        // Ensure zero raw PII leaks into tokenized text
        assert!(!tokenized.contains("3174011205880001"));
        assert!(!tokenized.contains("CIF-EQ-000101"));
        assert!(!tokenized.contains("POL-EQ-2026-0001"));
        assert!(!tokenized.contains("123456789012"));
        assert!(!tokenized.contains("+6281200001001"));
        assert!(!tokenized.contains("0812-0000-1002"));
        assert!(!tokenized.contains("adrian.halim@example.test"));

        // Deterministic token reuse for duplicate NIK
        assert_eq!(tokenized.matches("<PII_NIK_01>").count(), 2);
        assert!(tokenized.contains("<PII_CIF_01>"));
        assert!(tokenized.contains("<PII_POLICY_01>"));
        assert!(tokenized.contains("<PII_ACCOUNT_01>"));
        assert!(tokenized.contains("<PII_PHONE_01>"));
        assert!(tokenized.contains("<PII_PHONE_02>"));
        assert!(tokenized.contains("<PII_EMAIL_01>"));
        assert_eq!(tokens.len(), 7);

        // Exact lossless round-trip detokenization
        let (restored, count) = vault.detokenize_in_memory(&tokenized);
        assert_eq!(restored, original);
        assert_eq!(count, 8);
    }

    #[test]
    fn test_aes_256_gcm_vault_roundtrip() {
        let key = [0x42u8; 32];
        let payload = br#"{"token_to_raw":{"<PII_NIK_01>":"3174011205880001"}}"#;

        let encrypted = encrypt_bytes(&key, payload).expect("encryption must succeed");
        assert!(!encrypted.contains("3174011205880001"));

        let decrypted = decrypt_bytes(&key, &encrypted).expect("decryption must succeed");
        assert_eq!(decrypted, payload);

        // Wrong key must fail authentication
        let wrong_key = [0x99u8; 32];
        assert!(decrypt_bytes(&wrong_key, &encrypted).is_err());
    }

    #[test]
    fn test_normalize_phone_and_cif() {
        assert_eq!(normalize_phone("0812-0000-1001"), "+6281200001001");
        assert_eq!(normalize_phone("62812 0000 1001"), "+6281200001001");
        assert_eq!(normalize_phone("+6281200001001"), "+6281200001001");
        assert_eq!(normalize_phone("081200001001"), "+6281200001001");

        assert_eq!(normalize_cif("  cif-eq-000101 "), "CIF-EQ-000101");
        assert_eq!(normalize_cif("CIF-EQ-000102"), "CIF-EQ-000102");
    }
}
