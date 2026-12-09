# ==============================================================================
# Stage 1: Build equity-core-rust (Axum + SQLx + Redis)
# ==============================================================================
FROM rust:1.85-slim-bookworm AS builder

WORKDIR /app

# Copy manifest & source
COPY Cargo.toml ./
COPY src ./src

# Build release binary (runtime sqlx::query used so no DB needed at build time)
RUN cargo build --release

# ==============================================================================
# Stage 2: Minimal Runtime Image
# ==============================================================================
FROM debian:bookworm-slim AS runtime

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=builder /app/target/release/equity-core-rust /usr/local/bin/equity-core-rust

EXPOSE 8080

CMD ["equity-core-rust"]
