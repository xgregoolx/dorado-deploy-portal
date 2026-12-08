#!/bin/bash
# Pilotage du conteneur quorum (qsadmin via docker exec). Toutes les commandes
# sont idempotentes.
#
#   quorum_ctl.sh init --ip 10.0.10.104 [--ca-cn DoradoQuorumCA] [--esn ESN ...]
#       IP d'écoute, CA interne, re-signature du cert serveur du quorum par
#       cette CA (sinon les baies le rejettent : "unknown CA"), whitelist.
#   quorum_ctl.sh whitelist ESN [ESN ...]
#   quorum_ctl.sh sign <csr_baie> <cert_sortie> [<ca_sortie>]
#       Signe le CSR HyperMetro d'une baie, écrit le cert signé et la CA
#       (cps_ca.crt) à importer sur la baie.
#   quorum_ctl.sh status
#
# Cf PROGRESS.md §16.11 / §16.12.
set -euo pipefail
CONTAINER=${QUORUM_CONTAINER:-dorado-quorum}
QS=/opt/quorum_server

qsadmin() {  # qsadmin "cmd1" "cmd2" ... -> sortie brute
    { printf '%s\n' "$@"; echo exit; } | docker exec -i "$CONTAINER" timeout 60 qsadmin 2>&1
}

qsadmin_ok() {  # échoue si une des commandes n'a pas renvoyé de succès
    local out
    out=$(qsadmin "$@")
    echo "$out" | grep -v -E '^(start main!|Waiting for connecting|admin:/>Logout\.)' | sed '/^\s*$/d'
    if echo "$out" | grep -q -E 'Error|failed|Failed'; then
        echo "ERREUR qsadmin: $*" >&2
        return 1
    fi
}

cx() { docker exec "$CONTAINER" bash -c "$1"; }

whitelist() {
    local current esn
    current=$(qsadmin "show white_list")
    for esn in "$@"; do
        if echo "$current" | grep -q "cert sn: *$esn"; then
            echo "whitelist: $esn déjà présent"
        else
            qsadmin_ok "add white_list sn=$esn"
        fi
    done
}

cmd_init() {
    local ip="" ca_cn="DoradoQuorumCA" esns=()
    while [ $# -gt 0 ]; do
        case "$1" in
            --ip) ip=$2; shift 2 ;;
            --ca-cn) ca_cn=$2; shift 2 ;;
            --esn) esns+=("$2"); shift 2 ;;
            *) echo "option inconnue: $1" >&2; exit 2 ;;
        esac
    done
    [ -n "$ip" ] || { echo "--ip obligatoire" >&2; exit 2; }

    # 1. IP d'écoute
    if qsadmin "show server_ip" | grep -q -E "^\s*[0-9]+\s+$ip\s+30002"; then
        echo "server_ip: $ip déjà configurée"
    else
        qsadmin_ok "add server_ip ip=$ip"
    fi

    # 2. CA interne de signature
    if qsadmin "show tls_ca" | grep -q -E "commonName:\s*:\s*$ca_cn\s*$"; then
        echo "tls_ca: $ca_cn déjà active"
    else
        qsadmin_ok "change tls_ca days=3650 CN=$ca_cn"
    fi

    # 3. Cert serveur du quorum signé par cette CA + CA de confiance = cette CA
    local issuer
    issuer=$(cx "openssl x509 -in $QS/conf/hm_third_cert/qs_cert.crt -noout -issuer 2>/dev/null" || true)
    if echo "$issuer" | grep -q "CN *= *$ca_cn"; then
        echo "cert serveur quorum: déjà signé par $ca_cn"
    else
        echo "cert serveur quorum: re-signature par $ca_cn (issuer actuel: $issuer)"
        # L'import vide la whitelist : on la sauvegarde pour la restaurer.
        local saved
        saved=$(qsadmin "show white_list" | sed -n 's/.*cert sn: *\([A-Za-z0-9]*\).*/\1/p')
        qsadmin_ok "export tls_cert force_export=true"
        qsadmin_ok "generate tls_cert csr=qs_certreq.csr cert_name=qs_cert_signed.crt"
        qsadmin_ok "import tls_cert cert_name=hm_third_cert ca=cps_ca.crt cert=qs_cert_signed.crt"
        # shellcheck disable=SC2086
        [ -z "$saved" ] || whitelist $saved
    fi

    # 4. Whitelist
    [ ${#esns[@]} -eq 0 ] || whitelist "${esns[@]}"
    cmd_status
}

cmd_sign() {
    local csr=$1 out=$2 ca_out=${3:-}
    local base name
    base=$(basename "$csr" .csr)
    name="${base}_$(date +%s)"
    docker cp "$csr" "$CONTAINER:$QS/export_import/$name.csr"
    qsadmin_ok "generate tls_cert csr=$name.csr cert_name=$name.crt"
    docker cp "$CONTAINER:$QS/export_import/$name.crt" "$out"
    [ -z "$ca_out" ] || docker cp "$CONTAINER:$QS/export_import/cps_ca.crt" "$ca_out"
    openssl x509 -in "$out" -noout -subject -issuer
}

cmd_status() {
    qsadmin "show tls_ca" "show tls_cert" "show white_list" "show server_ip" \
        | grep -v -E '^(start main!|Waiting for connecting|admin:/>Logout\.)' | sed '/^\s*$/d'
}

case "${1:-}" in
    init) shift; cmd_init "$@" ;;
    whitelist) shift; whitelist "$@" ;;
    sign) shift; [ $# -ge 2 ] || { echo "usage: sign <csr> <cert_out> [ca_out]" >&2; exit 2; }; cmd_sign "$@" ;;
    status) cmd_status ;;
    *) sed -n '2,16p' "$0"; exit 2 ;;
esac
