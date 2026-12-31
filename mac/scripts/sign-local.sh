#!/bin/sh
# 다시 빌드해도 권한(TCC)이 풀리지 않게, 로그인 키체인의 자체 서명 인증서 하나로 늘 같은 서명자를 쓴다.
# 지정 요건(designated requirement) = 번들 ID + 인증서 지문. cdhash 가 바뀌어도 이 요건은 같다.
set -eu
umask 077
app=$1
label='openskydive Local Code Signing'
bundle_id=${BUNDLE_ID:-local.hejo.mac}   # 시험 앱은 BUNDLE_ID=local.hejo.setuptest
# 로그인 키체인은 무인 셸에서 「User interaction is not allowed」로 막혀, 서명 전용 키체인을 따로 둔다.
# 이 키체인에는 이 자체 서명 키 하나만 들어 있고, 사용자 키체인 검색 목록에는 넣지 않는다.
keychain="$HOME/Library/Application Support/openskydive/signing.keychain-db"
kcpass='openskydive-local'
[ -f "$keychain" ] || /usr/bin/security create-keychain -p "$kcpass" "$keychain"
/usr/bin/security unlock-keychain -p "$kcpass" "$keychain"
/usr/bin/security set-keychain-settings "$keychain"   # 자동 잠금 끔
work=$(mktemp -d)
orig_list=$(/usr/bin/security list-keychains -d user | sed 's/^ *"//; s/"$//')
restore_list() { echo "$orig_list" | tr '\n' '\0' | xargs -0 /usr/bin/security list-keychains -d user -s; }
cleanup() { restore_list; rm -f "$work"/cert.pem "$work"/key.pem "$work"/cert.cnf "$work"/identity.p12 "$work"/pass "$work"/gen.log; rmdir "$work"; }
trap cleanup EXIT
if ! /usr/bin/security find-certificate -c "$label" -p "$keychain" > "$work/cert.pem" 2>/dev/null; then
    echo "인증서 「${label}」을 처음 만든다(한 번만)." >&2
    cat > "$work/cert.cnf" <<CONF
[req]
prompt = no
distinguished_name = name
x509_extensions = ext
[name]
CN = $label
[ext]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = critical, codeSigning
CONF
    /usr/bin/openssl req -x509 -newkey rsa:3072 -nodes -sha256 -days 7300 \
        -config "$work/cert.cnf" -keyout "$work/key.pem" -out "$work/cert.pem" 2>"$work/gen.log"
    /usr/bin/openssl rand -hex 24 > "$work/pass"
    /usr/bin/openssl pkcs12 -export -inkey "$work/key.pem" -in "$work/cert.pem" -name "$label" \
        -out "$work/identity.p12" -keypbe PBE-SHA1-3DES -certpbe PBE-SHA1-3DES -macalg sha1 -passout "file:$work/pass"
    /usr/bin/security import "$work/identity.p12" -k "$keychain" -f pkcs12 -P "$(cat "$work/pass")" -x -T /usr/bin/codesign
    /usr/bin/security set-key-partition-list -S apple-tool:,apple: -s -k "$kcpass" "$keychain" >/dev/null
fi
fp=$(/usr/bin/openssl x509 -in "$work/cert.pem" -noout -fingerprint -sha1 | tr -d ':' | cut -d= -f2)
req="identifier \"$bundle_id\" and certificate leaf = H\"$fp\""
# codesign 은 검색 목록에 있는 키체인에서만 키를 찾는다. 서명하는 동안만 넣고 끝나면 원래 목록으로 돌린다.
echo "$orig_list" | tr '\n' '\0' | xargs -0 /usr/bin/security list-keychains -d user -s "$keychain"
/usr/bin/codesign --force --sign "$fp" --keychain "$keychain" --timestamp=none -r="designated => $req" "$app"
/usr/bin/codesign --verify --strict -R="$req" "$app"
echo "서명: $req"
