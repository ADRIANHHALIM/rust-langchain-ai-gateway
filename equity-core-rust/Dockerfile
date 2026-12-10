# ==============================================================================
# Stage 1: Build equity-core-rust (supports 100% offline build via cargo vendor)
# ==============================================================================
FROM rust:1.89-slim-bookworm AS builder

WORKDIR /app

# Copy manifest, source, and optional vendored crates (.cargo/config.toml + vendor/)
COPY . .

# Automatically build offline when vendor/ + .cargo/config.toml are present
RUN if [ -f .cargo/config.toml ] && [ -d vendor ]; then \
        echo "Building equity-core-rust in 100% OFFLINE vendored mode..." && \
        cargo build --release --offline; \
    else \
        echo "Building equity-core-rust in online mode..." && \
        cargo build --release; \
    fi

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
