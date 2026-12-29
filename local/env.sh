# shellcheck shell=bash
# Settings of the services when they run natively against compose.yaml. To be sourced with the name of a service, in the
# folder of that service and in a subshell, so that the settings of one never reach another:
#
#   (. ../infrastructure/local/env.sh tenants && npm start)
#
# Every service gets ports of its own, clear of the ones that compose.yaml publishes: 81xx for the API, 91xx for the
# metrics. What is not set here has its default: with APP_ENV=local the tokens are checked against the Keycloak of
# compose.yaml. LOG_LEVEL and the like can be set in front, or after this file.

case "${1:-}" in
  tenants | payments | audit | markets | trading | market-data | market-maker) ;;
  *)
    echo "usage: . env.sh tenants|payments|audit|markets|trading|market-data|market-maker" >&2
    # shellcheck disable=SC2317 # the exit is for a call without the dot
    return 2 2> /dev/null || exit 2
    ;;
esac

export APP_ENV=local
export NATS_URL=nats://localhost:4222

case "$1" in
  tenants)
    export PORT=8101 METRICS_PORT=9101
    export DATABASE_URL=postgres://tenants:tenants@localhost:5432/tenants # hooks:allow local development only
    export KEYCLOAK_URL=http://localhost:8081 KEYCLOAK_REALM=chance KEYCLOAK_CLIENT_ID=tenants
    export KEYCLOAK_CLIENT_SECRET=tenants-local-secret # hooks:allow local development only
    export MARKETS_BASE_URL=http://localhost:8104 MARKETS_ADMISSION_CLIENT_ID=tenants-markets
    export MARKETS_ADMISSION_CLIENT_SECRET=tenants-markets-local-secret # hooks:allow local development only
    # The service's own flags for a local run: share links are on. Without the folder they are off.
    export RUNTIME_CONFIG_DIR=local-runtime
    ;;
  payments)
    export PORT=8102 METRICS_PORT=9102
    export DATABASE_URL=postgres://payments:payments@localhost:5432/payments # hooks:allow local development only
    export PROVIDER_BASE_URL=http://localhost:8082
    export PROVIDER_API_KEY=provider-local-api-key # hooks:allow local development only
    export WEBHOOK_SECRET=provider-local-webhook-secret # hooks:allow local development only
    export TRADING_GRPC_URL=localhost:8125
    export KEYCLOAK_TOKEN_URL=http://localhost:8081/realms/chance/protocol/openid-connect/token # hooks:allow an address
    export KEYCLOAK_CLIENT_SECRET=payments-local-secret # hooks:allow local development only
    # A storm has a few users make hundreds of deposits.
    export MAX_PER_DAY_PER_USER=100000 MAX_PER_DAY_PER_TENANT=1000000
    export RUNTIME_CONFIG_DIR=local-runtime
    ;;
  audit)
    export PORT=8103 METRICS_PORT=9103
    export DATABASE_URL=postgres://audit:audit@localhost:5432/audit # hooks:allow local development only
    ;;
  markets)
    export PORT=8104 METRICS_PORT=9104
    export DATABASE_URL=postgres://markets:markets@localhost:5432/markets # hooks:allow local development only
    export TRADING_URL=http://localhost:8115
    export KEYCLOAK_URL=http://localhost:8081 KEYCLOAK_REALM=chance
    export MARKETS_CLIENT_SECRET=markets-local-secret # hooks:allow local development only
    export DATABASE_POOL_MAX=4 # as in the cluster: two Pods and a command fit into the limit of the role
    export MARKETS_PER_DAY_MAX=10000 SHARE_LINKS_PER_DAY_MAX=10000
    ;;
  trading)
    export PORT=8105 METRICS_PORT=9105 INTERNAL_PORT=8115 GRPC_PORT=8125
    export DATABASE_URL=postgres://trading:trading@localhost:5432/trading # hooks:allow local development only
    export DATABASE_POOL_MAX=4
    export USER_TRADES_PER_DAY_MAX=1000000 TENANT_TRADES_PER_DAY_MAX=1000000
    ;;
  market-data)
    export PORT=8106 METRICS_PORT=9106
    export DATABASE_URL=postgres://market_data:market_data@localhost:5432/market_data # hooks:allow local development only
    export DATABASE_POOL_MAX=4
    ;;
  market-maker)
    export PORT=8107 METRICS_PORT=9107
    export TRADING_URL=http://localhost:8115
    export KEYCLOAK_URL=http://localhost:8081 KEYCLOAK_REALM=chance
    export MARKET_MAKER_CLIENT_SECRET=market-maker-local-secret # hooks:allow local development only
    ;;
esac
