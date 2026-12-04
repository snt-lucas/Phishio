# Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
# e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
# Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.

"""Sincroniza os documentos de docs/ para o formato da GitHub Wiki.

Converte links relativos ao repositório principal em URLs absolutas do GitHub,
mapeia referências cruzadas entre arquivos de documentação para slugs da Wiki e
gera os arquivos estruturais Home.md, _Sidebar.md e _Footer.md.
"""

import argparse
from dataclasses import dataclass
from pathlib import Path
import posixpath
import re
import sys
from typing import Optional

REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
MARKDOWN_LINK_RE = re.compile(r"(!?\[[^\]]*\]\()([^)\s]+)((?:\s+\"[^\"]*\")?\))")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
REAL_TS_NET_RE = re.compile(r"[a-z0-9-]+\.[a-z0-9-]+\.ts\.net", re.IGNORECASE)
ALLOWED_PLACEHOLDER_HOSTS = frozenset(
    {
        "seu-servidor.tailnet.ts.net",
        "exemplo.tailnet.ts.net",
    }
)


@dataclass(frozen=True)
class WikiPageSpec:
    """Metadados de mapeamento entre um arquivo de docs/ e uma página da Wiki."""

    source_name: str
    slug: str
    title: str
    summary: str
    section: str


DEFAULT_PAGE_SPECS: tuple[WikiPageSpec, ...] = (
    WikiPageSpec(
        source_name="ANALISE_SINAIS_URL.md",
        slug="Analise-de-Sinais-de-URL",
        title="Análise de Sinais de URL",
        summary=(
            "Arquitetura do UrlAnalyzer, 11 sinais determinísticos, composição "
            "híbrida Noisy-OR, fast-path sem DOM e explicabilidade (XAI)."
        ),
        section="Motor de Detecção",
    ),
    WikiPageSpec(
        source_name="FUNCIONAMENTO_EXTENSAO.md",
        slug="Funcionamento-da-Extensao",
        title="Funcionamento da Extensão",
        summary=(
            "Visão didática da arquitetura cliente-servidor, uso dos ambientes "
            "prod/dev, banco vetorial e pré-requisitos de execução."
        ),
        section="Extensão Chrome",
    ),
    WikiPageSpec(
        source_name="EXTENSAO_FRONTEND_UX.md",
        slug="Extensao-Frontend-e-UX",
        title="Extensão: Front-end e UX",
        summary=(
            "Manifest V3, SSOT de configuração, gateway no Service Worker, "
            "fluxo LGPD, higienização anti-XSS e testes em Node.js."
        ),
        section="Extensão Chrome",
    ),
    WikiPageSpec(
        source_name="CICD_E_INFRAESTRUTURA.md",
        slug="CICD-e-Infraestrutura",
        title="CI/CD e Infraestrutura",
        summary=(
            "Esteira GitHub Actions, Self-Hosted Runner, Docker prod/dev, "
            "Tailscale Funnel, automação de releases e runbook operacional."
        ),
        section="Infraestrutura e Operação",
    ),
)


def validate_repo_slug(repo: str) -> str:
    """Valida e normaliza o identificador 'owner/repo' do repositório GitHub.

    Args:
        repo: Nome completo do repositório no formato ``usuario/repositorio``.

    Returns:
        Identificador normalizado sem espaços nas extremidades.

    Raises:
        ValueError: Se o identificador não obedecer ao padrão ``owner/repo``.
    """
    cleaned = repo.strip()
    if not REPO_SLUG_RE.match(cleaned):
        raise ValueError(
            f"Identificador de repositório inválido: '{repo}'. "
            "Esperado formato 'usuario/repositorio'."
        )
    return cleaned


def _extract_markdown_title(path: Path) -> str:
    """Extrai o primeiro título H1 de um arquivo Markdown ou deriva do nome."""
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return path.stem.replace("_", " ").replace("-", " ").title()


def _derive_slug_from_stem(stem: str) -> str:
    """Gera um slug compatível com URLs da GitHub Wiki a partir do nome do arquivo."""
    parts = [part for part in re.split(r"[^A-Za-z0-9]+", stem) if part]
    if not parts:
        return "Documentacao"
    return "-".join(part.capitalize() if part.isupper() else part for part in parts)


def discover_wiki_pages(
    docs_dir: Path,
    page_specs: tuple[WikiPageSpec, ...] = DEFAULT_PAGE_SPECS,
) -> list[WikiPageSpec]:
    """Descobre e ordena as páginas da Wiki a partir dos arquivos em docs/.

    Args:
        docs_dir: Diretório contendo os documentos Markdown de origem.
        page_specs: Especificações curadas para ordenação e metadados de páginas.

    Returns:
        Lista ordenada de metadados das páginas encontradas para publicação.

    Raises:
        FileNotFoundError: Se ``docs_dir`` não existir ou não for um diretório.
        ValueError: Se nenhum arquivo ``*.md`` for encontrado em ``docs_dir``.
    """
    if not docs_dir.is_dir():
        raise FileNotFoundError(f"Diretório de documentação não encontrado: {docs_dir}")

    pages: list[WikiPageSpec] = []
    known_names: set[str] = set()

    for spec in page_specs:
        candidate = docs_dir / spec.source_name
        if candidate.is_file():
            pages.append(spec)
            known_names.add(spec.source_name)

    for extra_path in sorted(docs_dir.glob("*.md"), key=lambda item: item.name.lower()):
        if extra_path.name in known_names:
            continue
        pages.append(
            WikiPageSpec(
                source_name=extra_path.name,
                slug=_derive_slug_from_stem(extra_path.stem),
                title=_extract_markdown_title(extra_path),
                summary="Documentação técnica complementar do repositório.",
                section="Documentação Adicional",
            )
        )

    if not pages:
        raise ValueError(f"Nenhum arquivo Markdown encontrado em {docs_dir}.")

    return pages


def _rewrite_link_target(
    target: str,
    repo: str,
    branch: str,
    doc_slug_map: dict[str, str],
) -> str:
    """Converte um destino de link Markdown relativo para o contexto da Wiki."""
    if target.startswith(("http://", "https://", "mailto:", "#")):
        return target

    path_part, sep, fragment = target.partition("#")
    anchor = f"#{fragment}" if sep else ""
    if not path_part:
        return target

    is_dir = path_part.endswith("/")
    normalized = posixpath.normpath(f"docs/{path_part}")
    if normalized == ".." or normalized.startswith("../"):
        return target

    if normalized.startswith("docs/"):
        doc_rel = normalized[len("docs/") :]
        if doc_rel in doc_slug_map:
            return f"{doc_slug_map[doc_rel]}{anchor}"

    if normalized == ".":
        return f"https://github.com/{repo}/tree/{branch}{anchor}"

    kind = "tree" if is_dir else "blob"
    return f"https://github.com/{repo}/{kind}/{branch}/{normalized}{anchor}"


def rewrite_markdown_links(
    markdown_text: str,
    repo: str,
    branch: str,
    doc_slug_map: dict[str, str],
) -> str:
    """Reescreve links relativos fora de blocos de código cercados.

    Args:
        markdown_text: Conteúdo Markdown original lido de ``docs/``.
        repo: Identificador ``owner/repo`` do repositório no GitHub.
        branch: Branch principal usada na composição das URLs absolutas.
        doc_slug_map: Mapa de nome de arquivo em ``docs/`` para slug na Wiki.

    Returns:
        Texto Markdown com links relativos convertidos para o contexto da Wiki.
    """
    output_lines: list[str] = []
    in_fence = False
    fence_marker = ""

    for line in markdown_text.splitlines():
        fence_match = FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ""
            output_lines.append(line)
            continue

        if in_fence:
            output_lines.append(line)
            continue

        rewritten_line = MARKDOWN_LINK_RE.sub(
            lambda m: (
                f"{m.group(1)}"
                f"{_rewrite_link_target(m.group(2), repo, branch, doc_slug_map)}"
                f"{m.group(3)}"
            ),
            line,
        )
        output_lines.append(rewritten_line)

    trailing_newline = "\n" if markdown_text.endswith("\n") else ""
    return "\n".join(output_lines) + trailing_newline


def _assert_no_private_host_leak(content: str, label: str) -> None:
    """Bloqueia sincronização caso haja hostname privado .ts.net não mascarado."""
    for match in REAL_TS_NET_RE.findall(content):
        if match.lower() not in ALLOWED_PLACEHOLDER_HOSTS:
            raise ValueError(
                f"Possível domínio privado Tailscale detectado em '{label}': {match}"
            )


def _group_pages_by_section(pages: list[WikiPageSpec]) -> list[tuple[str, list[WikiPageSpec]]]:
    """Agrupa páginas preservando a ordem de aparição das seções."""
    grouped: dict[str, list[WikiPageSpec]] = {}
    for page in pages:
        grouped.setdefault(page.section, []).append(page)
    return list(grouped.items())


def build_home_page(pages: list[WikiPageSpec], repo: str, branch: str) -> str:
    """Constrói o conteúdo de Home.md da GitHub Wiki.

    Args:
        pages: Lista ordenada de páginas que compõem o índice.
        repo: Identificador ``owner/repo`` do repositório principal.
        branch: Branch usada nos links de referência do repositório.

    Returns:
        Conteúdo Markdown completo para a página ``Home.md``.
    """
    repo_base = f"https://github.com/{repo}"
    lines = [
        "# Phishio — Wiki Técnica",
        "",
        (
            "Documentação técnica oficial do **Phishio**, sistema híbrido de detecção "
            "de phishing em tempo real que combina extensão Chrome (Manifest V3), "
            "análise estrutural determinística de URLs, motor vetorial TF-IDF/cosseno "
            "em FastAPI, cache em MongoDB e explicabilidade dos alertas (XAI)."
        ),
        "",
        "> **Fonte Única de Verdade:** estas páginas são sincronizadas automaticamente "
        f"a partir da pasta [`docs/`]({repo_base}/tree/{branch}/docs) do repositório principal.",
        "",
        "## Índice da Documentação",
        "",
    ]

    for section, section_pages in _group_pages_by_section(pages):
        lines.append(f"### {section}")
        lines.append("")
        lines.append("| Página | Conteúdo |")
        lines.append("| :--- | :--- |")
        for page in section_pages:
            lines.append(f"| **[{page.title}]({page.slug})** | {page.summary} |")
        lines.append("")

    lines.extend(
        [
            "## Referências do Repositório",
            "",
            f"- [README principal]({repo_base}/blob/{branch}/README.md)",
            f"- [Registro de Alterações (CHANGELOG)]({repo_base}/blob/{branch}/CHANGELOG.md)",
            f"- [Releases publicadas]({repo_base}/releases)",
            f"- [Licença e Propriedade Intelectual]({repo_base}/blob/{branch}/LICENSE)",
            "",
        ]
    )
    return "\n".join(lines)


def build_sidebar_page(pages: list[WikiPageSpec], repo: str, branch: str) -> str:
    """Constrói o menu lateral fixo (_Sidebar.md) da GitHub Wiki.

    Args:
        pages: Lista ordenada de páginas exibidas na navegação lateral.
        repo: Identificador ``owner/repo`` do repositório principal.
        branch: Branch usada nos links para arquivos do repositório.

    Returns:
        Conteúdo Markdown completo para ``_Sidebar.md``.
    """
    repo_base = f"https://github.com/{repo}"
    lines = [
        "### Phishio",
        "",
        "- [Início (Home)](Home)",
        "",
    ]

    for section, section_pages in _group_pages_by_section(pages):
        lines.append(f"#### {section}")
        for page in section_pages:
            lines.append(f"- [{page.title}]({page.slug})")
        lines.append("")

    lines.extend(
        [
            "#### Repositório",
            f"- [Código-fonte]({repo_base})",
            f"- [README]({repo_base}/blob/{branch}/README.md)",
            f"- [CHANGELOG]({repo_base}/blob/{branch}/CHANGELOG.md)",
            f"- [Releases]({repo_base}/releases)",
            f"- [Licença]({repo_base}/blob/{branch}/LICENSE)",
            "",
        ]
    )
    return "\n".join(lines)


def build_footer_page(repo: str, branch: str) -> str:
    """Constrói o rodapé padrão (_Footer.md) da GitHub Wiki.

    Args:
        repo: Identificador ``owner/repo`` do repositório principal.
        branch: Branch usada nos links para ``LICENSE`` e ``docs/``.

    Returns:
        Conteúdo Markdown completo para ``_Footer.md``.
    """
    license_url = f"https://github.com/{repo}/blob/{branch}/LICENSE"
    docs_url = f"https://github.com/{repo}/tree/{branch}/docs"
    return (
        "Phishio — Autoria de Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud) "
        "e Pedro Lückeroth (Front-end). Todos os direitos reservados; leitura e modificação "
        f"permitidas apenas para fins acadêmicos ([LICENSE]({license_url})). "
        f"Sincronizado automaticamente a partir de [`docs/`]({docs_url}).\n"
    )


def sync_wiki_directory(
    docs_dir: Path,
    wiki_dir: Path,
    repo: str,
    branch: str = "main",
    clean_stale: bool = True,
    page_specs: tuple[WikiPageSpec, ...] = DEFAULT_PAGE_SPECS,
) -> list[Path]:
    """Gera e grava todos os arquivos da Wiki em wiki_dir de forma atômica (fail-closed).

    Valida todas as páginas geradas contra vazamentos de hostnames privados antes
    de criar o diretório de destino ou gravar qualquer arquivo.

    Args:
        docs_dir: Diretório de origem contendo os documentos Markdown.
        wiki_dir: Diretório local do checkout da Wiki de destino.
        repo: Identificador ``owner/repo`` do repositório GitHub.
        branch: Branch principal usada nos links absolutos.
        clean_stale: Se verdadeiro, remove páginas ``*.md`` obsoletas de ``wiki_dir``.
        page_specs: Especificações curadas injetáveis para ordenação das páginas.

    Returns:
        Lista ordenada dos caminhos gravados em ``wiki_dir``.

    Raises:
        FileNotFoundError: Se ``docs_dir`` não existir.
        ValueError: Se ``repo`` for inválido, ``docs_dir`` estiver vazio ou houver
            detecção de hostname ``.ts.net`` privado em qualquer página gerada.
    """
    validated_repo = validate_repo_slug(repo)
    pages = discover_wiki_pages(docs_dir, page_specs=page_specs)
    doc_slug_map = {page.source_name: page.slug for page in pages}

    generated_files: dict[str, str] = {
        "Home.md": build_home_page(pages, validated_repo, branch),
        "_Sidebar.md": build_sidebar_page(pages, validated_repo, branch),
        "_Footer.md": build_footer_page(validated_repo, branch),
    }

    for page in pages:
        raw_content = (docs_dir / page.source_name).read_text(encoding="utf-8")
        rewritten = rewrite_markdown_links(
            raw_content, validated_repo, branch, doc_slug_map
        )
        if not rewritten.endswith("\n"):
            rewritten += "\n"
        generated_files[f"{page.slug}.md"] = rewritten

    # Validação fail-closed integral antes de qualquer escrita em disco.
    for filename, content in generated_files.items():
        _assert_no_private_host_leak(content, filename)

    wiki_dir.mkdir(parents=True, exist_ok=True)
    written_paths: list[Path] = []
    for filename, content in generated_files.items():
        target_path = wiki_dir / filename
        target_path.write_text(content, encoding="utf-8", newline="\n")
        written_paths.append(target_path)

    if clean_stale:
        expected_names = set(generated_files.keys())
        for existing in wiki_dir.glob("*.md"):
            if existing.name not in expected_names:
                existing.unlink()

    return sorted(written_paths, key=lambda path: path.name.lower())


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    """Interpreta os argumentos da linha de comando.

    Args:
        argv: Lista opcional de argumentos (padrão ``sys.argv[1:]``).

    Returns:
        Namespace com as opções ``docs_dir``, ``wiki_dir``, ``repo``, ``branch`` e ``no_clean``.
    """
    parser = argparse.ArgumentParser(
        description="Sincroniza docs/ do Phishio para um checkout da GitHub Wiki."
    )
    parser.add_argument(
        "--docs-dir",
        type=Path,
        default=Path("docs"),
        help="Diretório de origem contendo os arquivos Markdown (padrão: docs).",
    )
    parser.add_argument(
        "--wiki-dir",
        type=Path,
        required=True,
        help="Diretório local do checkout .wiki.git de destino.",
    )
    parser.add_argument(
        "--repo",
        required=True,
        help="Repositório GitHub no formato 'usuario/repositorio'.",
    )
    parser.add_argument(
        "--branch",
        default="main",
        help="Branch principal usada nos links absolutos (padrão: main).",
    )
    parser.add_argument(
        "--no-clean",
        action="store_true",
        help="Não remover páginas .md antigas no diretório da Wiki que não existam mais em docs/.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    """Ponto de entrada CLI do gerador de Wiki.

    Args:
        argv: Lista opcional de argumentos passados ao parser CLI.

    Returns:
        Código de saída ``0`` em sucesso ou ``1`` em erro de validação/execução.
    """
    args = parse_args(argv)
    try:
        written = sync_wiki_directory(
            docs_dir=args.docs_dir,
            wiki_dir=args.wiki_dir,
            repo=args.repo,
            branch=args.branch,
            clean_stale=not args.no_clean,
        )
    except Exception as exc:
        print(f"[ERRO] Falha ao sincronizar Wiki: {exc}", file=sys.stderr)
        return 1

    print(f"[OK] {len(written)} arquivos sincronizados para a Wiki em {args.wiki_dir}:")
    for path in written:
        print(f" - {path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
