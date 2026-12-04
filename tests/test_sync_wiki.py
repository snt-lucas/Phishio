# Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
# e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
# Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.

"""Testes unitários e de integração para o sincronizador da GitHub Wiki."""

from pathlib import Path
import re
import sys

import pytest

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.sync_wiki import (  # noqa: E402
    DEFAULT_PAGE_SPECS,
    main,
    rewrite_markdown_links,
    sync_wiki_directory,
    validate_repo_slug,
)

RELATIVE_LINK_OUTSIDE_REPO_RE = re.compile(r"\]\(\.\./")


def test_rewrite_relative_file_and_directory_links():
    """Links relativos para arquivos e diretórios devem virar URLs absolutas do GitHub."""
    raw = (
        "Veja [`Dockerfile`](../Dockerfile), "
        "[`config.js`](../extension/config.js#L10) e "
        "a pasta [`runtime/`](../runtime/)."
    )
    rewritten = rewrite_markdown_links(
        raw,
        repo="usuario/Phishio",
        branch="main",
        doc_slug_map={},
    )

    assert "](https://github.com/usuario/Phishio/blob/main/Dockerfile)" in rewritten
    assert "](https://github.com/usuario/Phishio/blob/main/extension/config.js#L10)" in rewritten
    assert "](https://github.com/usuario/Phishio/tree/main/runtime)" in rewritten


def test_rewrite_sibling_doc_links_to_wiki_slugs():
    """Referências entre documentos de docs/ devem virar slugs internos da Wiki."""
    slug_map = {
        "ANALISE_SINAIS_URL.md": "Analise-de-Sinais-de-URL",
        "EXTENSAO_FRONTEND_UX.md": "Extensao-Frontend-e-UX",
        "CICD_E_INFRAESTRUTURA.md": "CICD-e-Infraestrutura",
    }
    raw = (
        "Leia [Análise](./ANALISE_SINAIS_URL.md#secao-4), "
        "[UX](../docs/EXTENSAO_FRONTEND_UX.md) e "
        "[CI/CD](CICD_E_INFRAESTRUTURA.md)."
    )
    rewritten = rewrite_markdown_links(
        raw,
        repo="usuario/Phishio",
        branch="main",
        doc_slug_map=slug_map,
    )

    assert "[Análise](Analise-de-Sinais-de-URL#secao-4)" in rewritten
    assert "[UX](Extensao-Frontend-e-UX)" in rewritten
    assert "[CI/CD](CICD-e-Infraestrutura)" in rewritten


def test_rewrite_preserves_external_links_anchors_and_code_fences():
    """Links externos, âncoras locais e blocos de código cercados não devem ser alterados."""
    raw = (
        "Consulte [Site](https://example.com) ou [Seção](#local).\n\n"
        "```markdown\n"
        "[não alterar](../Dockerfile)\n"
        "```\n\n"
        "Fora do bloco: [alterar](../README.md)\n"
    )
    rewritten = rewrite_markdown_links(
        raw,
        repo="usuario/Phishio",
        branch="main",
        doc_slug_map={},
    )

    assert "[Site](https://example.com)" in rewritten
    assert "[Seção](#local)" in rewritten
    assert "[não alterar](../Dockerfile)" in rewritten
    assert "[alterar](https://github.com/usuario/Phishio/blob/main/README.md)" in rewritten


def test_sync_real_docs_directory_generates_complete_wiki_without_broken_relative_links(
    tmp_path: Path,
):
    """Sincroniza o diretório docs/ real e garante geração completa sem links '../' soltos."""
    docs_dir = ROOT_DIR / "docs"
    wiki_dir = tmp_path / "wiki"

    written = sync_wiki_directory(
        docs_dir=docs_dir,
        wiki_dir=wiki_dir,
        repo="Lucas/Phishio",
        branch="main",
    )

    generated_names = {path.name for path in written}
    assert {"Home.md", "_Sidebar.md", "_Footer.md"}.issubset(generated_names)
    for spec in DEFAULT_PAGE_SPECS:
        assert f"{spec.slug}.md" in generated_names

    for md_file in written:
        text = md_file.read_text(encoding="utf-8")
        assert not RELATIVE_LINK_OUTSIDE_REPO_RE.search(text), (
            f"Link relativo '../' residual encontrado em {md_file.name}"
        )

    home_text = (wiki_dir / "Home.md").read_text(encoding="utf-8")
    sidebar_text = (wiki_dir / "_Sidebar.md").read_text(encoding="utf-8")
    footer_text = (wiki_dir / "_Footer.md").read_text(encoding="utf-8")
    assert "(Analise-de-Sinais-de-URL)" in home_text
    assert "(CICD-e-Infraestrutura)" in sidebar_text
    assert "Lucas Lima" in footer_text
    assert "Pedro Lückeroth" in footer_text


def test_sync_auto_discovers_new_doc_and_removes_stale_wiki_pages(tmp_path: Path):
    """Novos arquivos em docs/ são descobertos e páginas obsoletas são removidas da Wiki."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "NOVO_GUIA.md").write_text("# Guia de Arquitetura\n\nTexto.\n", encoding="utf-8")

    wiki_dir = tmp_path / "wiki"
    (wiki_dir / ".git").mkdir(parents=True)
    (wiki_dir / ".git" / "HEAD").write_text("ref: refs/heads/master\n", encoding="utf-8")
    stale_page = wiki_dir / "Pagina-Obsoleta.md"
    stale_page.write_text("Antiga", encoding="utf-8")

    exit_code = main(
        [
            "--docs-dir",
            str(docs_dir),
            "--wiki-dir",
            str(wiki_dir),
            "--repo",
            "Lucas/Phishio",
        ]
    )

    assert exit_code == 0
    assert (wiki_dir / "Novo-Guia.md").is_file()
    assert not stale_page.exists()
    assert (wiki_dir / ".git" / "HEAD").is_file()
    assert "Guia de Arquitetura" in (wiki_dir / "Home.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("bad_repo", ["", "sem-barra", "owner/repo/extra", "owner /repo"])
def test_validate_repo_slug_rejects_invalid_inputs(bad_repo: str):
    """Identificadores de repositório malformados devem falhar com ValueError."""
    with pytest.raises(ValueError):
        validate_repo_slug(bad_repo)


def test_sync_rejects_unmasked_tailscale_host_leak(tmp_path: Path):
    """Domínios .ts.net reais na documentação devem abortar sem gravação parcial."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "VALIDO.md").write_text("# Documento Limpo\n\nConteúdo.\n", encoding="utf-8")
    (docs_dir / "VAZAMENTO.md").write_text(
        "# Teste\n\nEndpoint: https://host-ficticio.tail000000.ts.net/\n",
        encoding="utf-8",
    )
    wiki_dir = tmp_path / "wiki"

    with pytest.raises(ValueError, match="Tailscale"):
        sync_wiki_directory(
            docs_dir=docs_dir,
            wiki_dir=wiki_dir,
            repo="Lucas/Phishio",
        )

    assert not wiki_dir.exists()
