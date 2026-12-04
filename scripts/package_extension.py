# Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
# e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
# Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.

"""Empacotador e validador seguro da extensão Chrome Phishio para releases."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile
from typing import Optional

SEMVER_TAG_RE = re.compile(
    r"^v[0-9]+\.[0-9]+\.[0-9]+(?:-(?:alpha|beta|rc)\.[0-9]+)?$"
)
REAL_TS_NET_RE = re.compile(r"[a-z0-9-]+\.[a-z0-9-]+\.ts\.net", re.IGNORECASE)
DEFAULT_API_KEY_NONEMPTY_RE = re.compile(r"""DEFAULT_API_KEY\s*:\s*["'][^"']+["']""")

EXCLUDED_FILES = frozenset({"config.local.js", ".DS_Store", "Thumbs.db"})
EXCLUDED_SUFFIXES = (".bkp", ".bak", ".tmp", ".pem", ".key", ".zip")
REQUIRED_EXTENSION_FILES = (
    "manifest.json",
    "config.js",
    "background.js",
    "content.js",
    "popup.html",
    "popup.js",
    "popup.css",
    "welcome.html",
    "welcome.js",
    "welcome.css",
)


def _should_exclude(rel_path: Path, include_local_config: bool) -> bool:
    name = rel_path.name
    lower_name = name.lower()
    if lower_name.startswith(".env"):
        return True
    if name == "config.local.js" and include_local_config:
        return False
    if name in EXCLUDED_FILES:
        return True
    if lower_name.endswith(EXCLUDED_SUFFIXES):
        return True
    if any(part.startswith(".git") for part in rel_path.parts):
        return True
    return False


def _collect_manifest_asset_paths(manifest: dict) -> list[str]:
    paths: list[str] = []

    bg = manifest.get("background")
    if isinstance(bg, dict) and isinstance(bg.get("service_worker"), str):
        paths.append(bg["service_worker"])

    for cs in manifest.get("content_scripts", []):
        if isinstance(cs, dict):
            for key in ("js", "css"):
                vals = cs.get(key, [])
                if isinstance(vals, list):
                    paths.extend(v for v in vals if isinstance(v, str))

    action = manifest.get("action")
    if isinstance(action, dict):
        if isinstance(action.get("default_popup"), str):
            paths.append(action["default_popup"])
        default_icon = action.get("default_icon")
        if isinstance(default_icon, str):
            paths.append(default_icon)
        elif isinstance(default_icon, dict):
            paths.extend(v for v in default_icon.values() if isinstance(v, str))

    icons = manifest.get("icons")
    if isinstance(icons, dict):
        paths.extend(v for v in icons.values() if isinstance(v, str))

    return paths


def verify_package(zip_path: Path, allow_local_config: bool = False) -> None:
    """Verifica integridade CRC, estrutura do Manifest V3 e ausência de segredos no `.zip`."""
    if not zip_path.exists():
        raise ValueError(f"Arquivo de pacote não encontrado: {zip_path}")

    with zipfile.ZipFile(zip_path, "r") as zf:
        corrupted = zf.testzip()
        if corrupted is not None:
            raise ValueError(f"Arquivo corrompido dentro do zip: {corrupted}")

        names = zf.namelist()
        if not names:
            raise ValueError("Pacote zip vazio.")

        names_set = set(names)
        for entry in names:
            if "\\" in entry or entry.startswith("/") or ".." in Path(entry).parts:
                raise ValueError(f"Caminho inseguro no pacote zip: {entry}")
            base = Path(entry).name
            lower_base = base.lower()
            if base == "config.local.js" and not allow_local_config:
                raise ValueError("config.local.js não pode estar presente em release pública.")
            if lower_base.startswith(".env") or lower_base.endswith(EXCLUDED_SUFFIXES):
                raise ValueError(f"Arquivo proibido encontrado no pacote zip: {entry}")

        missing_required = [f for f in REQUIRED_EXTENSION_FILES if f not in names_set]
        if missing_required:
            raise ValueError(
                f"Arquivos essenciais ausentes no pacote: {', '.join(missing_required)}"
            )

        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        if manifest.get("manifest_version") != 3:
            raise ValueError("manifest.json deve declarar manifest_version == 3.")

        for asset in _collect_manifest_asset_paths(manifest):
            normalized = asset.lstrip("./")
            if normalized not in names_set:
                raise ValueError(
                    f"Recurso declarado no manifest.json ausente no pacote: {asset}"
                )

        if not allow_local_config:
            for entry in names:
                if entry.lower().endswith(".js"):
                    js_text = zf.read(entry).decode("utf-8", errors="strict")
                    if REAL_TS_NET_RE.search(js_text):
                        raise ValueError(
                            f"Hostname Tailscale real encontrado em {entry} do pacote público."
                        )
                    if DEFAULT_API_KEY_NONEMPTY_RE.search(js_text):
                        raise ValueError(
                            f"DEFAULT_API_KEY preenchida encontrada em {entry} do pacote público."
                        )


def compute_sha256(file_path: Path) -> str:
    """Calcula o digest SHA-256 em blocos para verificação de integridade."""
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def package_extension(
    extension_dir: Path,
    output_zip: Path,
    include_local_config: bool = False,
) -> tuple[Path, Path]:
    """Empacota `extension/` em `.zip` determinístico, valida e gera `.sha256`."""
    if not extension_dir.is_dir():
        raise ValueError(f"Diretório da extensão não encontrado: {extension_dir}")

    output_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = output_zip.with_suffix(".zip.tmp")

    files_to_pack: list[tuple[Path, str]] = []
    for file_path in sorted(extension_dir.rglob("*")):
        if not file_path.is_file():
            continue
        rel = file_path.relative_to(extension_dir)
        if _should_exclude(rel, include_local_config=include_local_config):
            continue
        files_to_pack.append((file_path, rel.as_posix()))

    with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for src_file, arcname in files_to_pack:
            zf.write(src_file, arcname=arcname)

    try:
        verify_package(tmp_zip, allow_local_config=include_local_config)
    except Exception:
        tmp_zip.unlink(missing_ok=True)
        raise

    tmp_zip.replace(output_zip)

    sha256_hex = compute_sha256(output_zip)
    sha256_path = output_zip.with_name(f"{output_zip.name}.sha256")
    sha256_path.write_text(f"{sha256_hex}  {output_zip.name}\n", encoding="utf-8")
    return output_zip, sha256_path


def main(argv: Optional[list[str]] = None) -> int:
    """Ponto de entrada CLI para empacotamento e validação da extensão."""
    project_root = Path(__file__).resolve().parent.parent

    parser = argparse.ArgumentParser(
        description="Empacota a extensão Chrome do Phishio com validação de integridade e segurança."
    )
    parser.add_argument(
        "--tag",
        default="",
        help="Tag SemVer da release (ex.: v1.0.0-beta.1).",
    )
    parser.add_argument(
        "--extension-dir",
        type=Path,
        default=project_root / "extension",
        help="Diretório de origem da extensão (padrão: extension/).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=project_root / "dist",
        help="Diretório de saída do .zip e .sha256 (padrão: dist/).",
    )
    parser.add_argument(
        "--include-local-config",
        action="store_true",
        help="Inclui config.local.js no pacote (uso exclusivo em distribuição privada, nunca em CI público).",
    )

    args = parser.parse_args(argv)
    tag = args.tag.strip()
    if tag and not SEMVER_TAG_RE.match(tag):
        print(
            f"[ERRO] Tag inválida '{tag}'. Use formato SemVer como v1.0.0 ou v1.0.0-beta.1.",
            file=sys.stderr,
        )
        return 1

    zip_name = f"phishio-extension-{tag}.zip" if tag else "phishio-extension.zip"
    output_zip = args.output_dir / zip_name

    try:
        zip_path, sha_path = package_extension(
            args.extension_dir,
            output_zip,
            include_local_config=args.include_local_config,
        )
    except ValueError as exc:
        print(f"[ERRO] {exc}", file=sys.stderr)
        return 1

    print(f"[OK] Pacote validado gerado em: {zip_path}")
    print(f"[OK] Checksum SHA-256 gerado em: {sha_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
