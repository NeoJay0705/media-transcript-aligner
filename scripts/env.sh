# Source this file: `source scripts/env.sh`
_mta_root="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
_mta_sp="$(ls -d "$_mta_root"/.venv/lib/python3.*/site-packages 2>/dev/null | head -n1)" || true
export PATH="${DENO_INSTALL:-$HOME/.deno}/bin:$PATH"
if [ -n "$_mta_sp" ]; then
  export LD_LIBRARY_PATH="$_mta_sp/nvidia/cublas/lib:$_mta_sp/nvidia/cudnn/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi
unset _mta_root _mta_sp
