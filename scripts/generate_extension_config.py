# Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
# e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
# Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.

"""Gera `extension/config.local.js` (gitignored) e valida arquivos `.env` sem vazar segredos."""

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Dict, Optional

_REQUIRED_PROD_KEYS = ("MONGO_URI", "PHISHIO_API_KEY", "LGPD_IP_SALT")


def _is_placeholder(value: str) -> bool:
    """Identifica valores de modelo (<...>) ainda não substituídos por segredos reais."""
    trimmed = value.strip()
    if not trimmed:
        return False
    if trimmed.startswith("<") and trimmed.endswith(">"):
        return True
    return any(
        marker in trimmed
        for marker in ("<SEU-HOST>", "<SUA-TAILNET>", "<SUA_PHISHIO_API_KEY>", "<GERE_")
    )


def parse_env_file(env_path: Path) -> Dict[str, str]:
    """Lê pares CHAVE=VALOR de um arquivo `.env` suportando CRLF, aspas e `=`/`#` no valor."""
    values: Dict[str, str] = {}
    if not env_path.exists():
        return values

    raw_text = env_path.read_text(encoding="utf-8-sig")
    for raw_line in raw_text.splitlines():
        line = raw_line.rstrip("\r").strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
            val = val[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        elif len(val) >= 2 and val[0] == "'" and val[-1] == "'":
            val = val[1:-1]
        if key:
            values[key] = val
    return values


def resolve_config(env_path: Optional[Path]) -> tuple[str, str]:
    """Resolve PHISHIO_API_ENDPOINT e PHISHIO_API_KEY dando prioridade ao ambiente do processo."""
    file_vars = parse_env_file(env_path) if env_path is not None else {}
    endpoint = (
        os.getenv("PHISHIO_API_ENDPOINT")
        or file_vars.get("PHISHIO_API_ENDPOINT", "")
    ).strip()
    api_key = (
        os.getenv("PHISHIO_API_KEY") or file_vars.get("PHISHIO_API_KEY", "")
    ).strip()
    return endpoint, api_key


def validate_prod_env(env_path: Path) -> Dict[str, bool]:
    """Valida se `.env.prod` contém as chaves obrigatórias válidas e sem placeholders."""
    if not env_path.exists():
        raise ValueError(f"Arquivo {env_path} não encontrado.")

    parsed = parse_env_file(env_path)
    missing_or_invalid = []
    for key in _REQUIRED_PROD_KEYS:
        val = parsed.get(key, "").strip()
        if not val or _is_placeholder(val):
            missing_or_invalid.append(key)

    if missing_or_invalid:
        joined = ", ".join(missing_or_invalid)
        raise ValueError(
            f"Variáveis obrigatórias ausentes, vazias ou com placeholder em {env_path}: {joined}."
        )

    endpoint = parsed.get("PHISHIO_API_ENDPOINT", "").strip()
    has_endpoint = bool(endpoint) and not _is_placeholder(endpoint)
    if endpoint and _is_placeholder(endpoint):
        raise ValueError(
            f"PHISHIO_API_ENDPOINT contém valor de placeholder em {env_path}."
        )
    if has_endpoint and not (
        endpoint.startswith("http://") or endpoint.startswith("https://")
    ):
        raise ValueError(
            "PHISHIO_API_ENDPOINT deve iniciar com 'http://' ou 'https://'."
        )

    return {"has_endpoint": has_endpoint}


def generate_config_file(
    env_path: Optional[Path], output_path: Path, allow_empty: bool = False
) -> Path:
    """Valida as configurações e grava o módulo `config.local.js`."""
    endpoint, api_key = resolve_config(env_path)

    if not endpoint:
        if not allow_empty:
            raise ValueError(
                "PHISHIO_API_ENDPOINT não definido nas variáveis de ambiente nem no arquivo .env."
            )
    else:
        if _is_placeholder(endpoint):
            raise ValueError(
                "PHISHIO_API_ENDPOINT contém placeholder não substituído."
            )
        if not (endpoint.startswith("http://") or endpoint.startswith("https://")):
            raise ValueError(
                "PHISHIO_API_ENDPOINT deve iniciar com 'http://' ou 'https://'."
            )

    if not api_key:
        if not allow_empty:
            raise ValueError(
                "PHISHIO_API_KEY não definido nas variáveis de ambiente nem no arquivo .env."
            )
    elif _is_placeholder(api_key):
        raise ValueError("PHISHIO_API_KEY contém placeholder não substituído.")

    normalized_endpoint = endpoint.rstrip("/") if endpoint else ""
    content = (
        "// Arquivo gerado automaticamente por scripts/generate_extension_config.py.\n"
        "// Mantido fora do Git via .gitignore.\n"
        "globalThis.PhishioLocalConfig = Object.freeze({\n"
        f"  API_ENDPOINT: {json.dumps(normalized_endpoint)},\n"
        f"  API_KEY: {json.dumps(api_key)},\n"
        "});\n"
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")
    return output_path


def main(argv: Optional[list[str]] = None) -> int:
    """Ponto de entrada CLI para gerar `extension/config.local.js` ou validar `.env.prod`."""
    project_root = Path(__file__).resolve().parent.parent
    default_env = (
        project_root / ".env.prod"
        if (project_root / ".env.prod").exists()
        else project_root / ".env"
    )
    default_output = project_root / "extension" / "config.local.js"

    parser = argparse.ArgumentParser(
        description="Gera extension/config.local.js a partir de .env ou variáveis de ambiente."
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=default_env,
        help="Caminho para o arquivo .env (padrão: .env.prod se existir, senão .env).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=default_output,
        help="Arquivo JS de saída (padrão: extension/config.local.js).",
    )
    parser.add_argument(
        "--allow-empty",
        action="store_true",
        help="Permite gerar o arquivo mesmo se endpoint ou api_key estiverem vazios.",
    )
    parser.add_argument(
        "--validate-prod-env",
        action="store_true",
        help="Valida as variáveis obrigatórias de produção no arquivo --env-file e sai sem gravar JS.",
    )

    args = parser.parse_args(argv)
    if args.validate_prod_env:
        try:
            status = validate_prod_env(args.env_file)
        except ValueError as exc:
            print(f"[ERRO] {exc}", file=sys.stderr)
            return 1
        flag = "true" if status["has_endpoint"] else "false"
        print(f"[OK] {args.env_file} validado. PHISHIO_API_ENDPOINT_CONFIGURED={flag}")
        return 0

    try:
        out = generate_config_file(args.env_file, args.output, allow_empty=args.allow_empty)
    except ValueError as exc:
        print(f"[ERRO] {exc}", file=sys.stderr)
        return 1

    print(f"[OK] Configuração local gerada em: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
