#!/usr/bin/env python3
"""Atualiza a lista automática de vídeos/lives do YouTube.

Gera:
  zebra-talk/novos-candidatos.md    possíveis Zebra Talks novos (título com "Zebra Talk") que ainda
                                    não estão no README da pasta, para conferência

Os arquivos README.md de cada pasta (curados à mão) não são alterados.
"""
import json
import re
import subprocess
import sys
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

SUBSTACK = "https://zcashbrazil.substack.com"
CANAL = "https://www.youtube.com/@zcashbrasil"
RAIZ = Path(__file__).resolve().parent.parent


CABECALHOS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "application/json, text/xml, application/rss+xml, */*",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
    "Referer": "https://zcashbrazil.substack.com/archive",
}


def baixar(url):
    req = urllib.request.Request(url, headers=CABECALHOS)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8")


def posts_via_api():
    posts, offset = [], 0
    while True:
        lote = json.loads(baixar(f"{SUBSTACK}/api/v1/archive?sort=new&limit=50&offset={offset}"))
        if not lote:
            break
        posts.extend(lote)
        offset += len(lote)
    return posts


def posts_via_sitemap_e_feed():
    """Plano B: sitemap (todos os endereços e datas) + feed RSS (títulos dos mais recentes)."""
    import re
    import xml.etree.ElementTree as ET

    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    raiz = ET.fromstring(baixar(f"{SUBSTACK}/sitemap.xml"))
    titulos = {}
    try:
        feed = ET.fromstring(baixar(f"{SUBSTACK}/feed"))
        for item in feed.iter("item"):
            titulos[(item.findtext("link") or "").split("?")[0]] = item.findtext("title")
    except Exception as e:
        print("Feed RSS indisponível:", e, file=sys.stderr)
    posts = []
    for u in raiz.findall("s:url", ns):
        loc = u.findtext("s:loc", namespaces=ns) or ""
        m = re.search(r"/p/([^/?#]+)$", loc)
        if not m:
            continue
        data = u.findtext("s:lastmod", namespaces=ns) or "1970-01-01T00:00:00Z"
        titulo = titulos.get(loc) or m.group(1).replace("-", " ").capitalize() + " (título pelo endereço)"
        posts.append({"type": "newsletter", "post_date": data, "title": titulo, "canonical_url": loc})
    return posts


def posts_via_feed():
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime

    feed = ET.fromstring(baixar(f"{SUBSTACK}/feed"))
    posts = []
    for item in feed.iter("item"):
        data = parsedate_to_datetime(item.findtext("pubDate")).astimezone(timezone.utc)
        posts.append({"type": "newsletter", "post_date": data.isoformat(),
                      "title": item.findtext("title"),
                      "canonical_url": (item.findtext("link") or "").split("?")[0]})
    return posts


def posts_substack():
    tentativas = [("API do arquivo", posts_via_api),
                  ("sitemap", posts_via_sitemap_e_feed),
                  ("feed RSS (só os mais recentes)", posts_via_feed)]
    for nome, funcao in tentativas:
        try:
            posts = funcao()
            if posts:
                print(f"Substack: {nome} funcionou ({len(posts)} textos).")
                return posts
            print(f"Substack: {nome} devolveu lista vazia.", file=sys.stderr)
        except Exception as e:
            print(f"Substack: {nome} falhou: {e!r}", file=sys.stderr)
    raise RuntimeError("todas as tentativas no Substack falharam")


def videos_youtube():
    vistos, itens = set(), []
    for aba in ("streams", "videos"):
        saida = subprocess.run(
            ["yt-dlp", "--flat-playlist", "--dump-json", "--no-warnings", f"{CANAL}/{aba}"],
            capture_output=True, text=True,
        )
        for linha in saida.stdout.splitlines():
            try:
                v = json.loads(linha)
            except json.JSONDecodeError:
                continue
            if v.get("id") and v["id"] not in vistos:
                vistos.add(v["id"])
                itens.append(v)
    return itens


def completar_datas(itens):
    """A lista rápida não traz datas; busca a data de publicação de cada vídeo."""
    urls = [f"https://www.youtube.com/watch?v={v['id']}" for v in itens]
    por_id = {v["id"]: v for v in itens}
    clientes = [None, "tv", "web_safari", "mweb", "ios"]
    for i in range(0, len(urls), 40):
        pendentes = [u for u in urls[i:i + 40] if "upload_date" not in por_id[u.split("=")[-1]]]
        for cliente in clientes:
            if not pendentes:
                break
            cmd = ["yt-dlp", "--skip-download", "--ignore-errors", "--no-warnings",
                   "--print", "%(id)s\t%(upload_date)s\t%(release_date)s"]
            if cliente:
                cmd += ["--extractor-args", f"youtube:player_client={cliente}"]
            saida = subprocess.run(cmd + pendentes, capture_output=True, text=True)
            for linha in saida.stdout.splitlines():
                partes = linha.split("\t")
                if len(partes) == 3 and partes[0] in por_id:
                    data = partes[2] if partes[2] not in ("NA", "") else partes[1]
                    if data not in ("NA", ""):
                        por_id[partes[0]]["upload_date"] = data
            pendentes = [u for u in pendentes if "upload_date" not in por_id[u.split("=")[-1]]]
            if pendentes and i == 0:
                erro = (saida.stderr.strip().splitlines() or ["sem mensagem"])[0][:200]
                print(f"YouTube datas (cliente {cliente or 'padrão'}): faltam {len(pendentes)} de 40. {erro}",
                      file=sys.stderr)
    sem = sum(1 for v in itens if "upload_date" not in v)
    print(f"YouTube: {len(itens) - sem} vídeos com data, {sem} sem data.")


def data_iso(texto):
    return datetime.fromisoformat(texto.replace("Z", "+00:00")).astimezone(timezone.utc)


def celula(texto):
    return (texto or "").replace("|", "/").replace("\n", " ").strip()


def tabela_por_ano(linhas, cabecalho):
    por_ano = defaultdict(list)
    for dt, cols in linhas:
        por_ano[dt.year].append((dt, cols))
    partes = []
    for ano in sorted(por_ano, reverse=True):
        partes.append(f"## {ano}\n")
        partes.append("| " + " | ".join(cabecalho) + " |")
        partes.append("|" + "|".join("---" for _ in cabecalho) + "|")
        for _, cols in sorted(por_ano[ano], key=lambda x: x[0]):
            partes.append("| " + " | ".join(cols) + " |")
        partes.append("")
    return "\n".join(partes)


def escrever_zona_z(posts):
    linhas = []
    for p in posts:
        if p.get("type") not in (None, "newsletter", "podcast", "thread"):
            continue
        dt = data_iso(p["post_date"])
        titulo = celula(p.get("title"))
        url = p.get("canonical_url") or f"{SUBSTACK}/p/{p.get('slug')}"
        linhas.append((dt, [dt.strftime("%d/%m/%Y"), titulo, f"[ler]({url})"]))
    texto = (
        "# Zona Z (lista automática)\n\n"
        f"Gerada a partir de {SUBSTACK}. Não edite à mão: o arquivo é refeito toda semana.\n\n"
        + tabela_por_ano(linhas, ["Data", "Título", "Link"])
    )
    (RAIZ / "zona-z" / "lista-automatica.md").write_text(texto, encoding="utf-8")
    return len(linhas)


def ids_ja_listados():
    texto = (RAIZ / "zebra-talk" / "README.md").read_text(encoding="utf-8")
    return set(re.findall(r"(?:watch\?v=|live/)([A-Za-z0-9_-]{11})", texto))


def escrever_youtube(videos):
    """Só considera vídeos com "Zebra Talk" no título que ainda não estão no README."""
    conhecidos = ids_ja_listados()
    novos = [v for v in videos
             if v["id"] not in conhecidos and re.search(r"zebra\s*talk", v.get("title") or "", re.I)]
    arquivo = RAIZ / "zebra-talk" / "novos-candidatos.md"
    if not novos:
        arquivo.unlink(missing_ok=True)
        return 0
    completar_datas(novos)
    linhas = []
    for v in novos:
        d = v.get("upload_date")
        data = f"{d[6:8]}/{d[4:6]}/{d[:4]}" if d else "sem data"
        linhas.append(f"| {data} | {celula(v.get('title'))} | [YouTube](https://www.youtube.com/watch?v={v['id']}) |")
    arquivo.write_text(
        "# Possíveis Zebra Talks novos\n\n"
        "Vídeos do canal com \"Zebra Talk\" no título que ainda não estão no [README](README.md). "
        "Confira, passe os que forem episódios para o README e este arquivo se atualiza sozinho.\n\n"
        "| Data | Título | Link |\n|---|---|---|\n" + "\n".join(linhas) + "\n",
        encoding="utf-8",
    )
    return len(novos)


def main():
    (RAIZ / "zebra-talk").mkdir(exist_ok=True)
    erros = 0
    try:
        todos = videos_youtube()
        n = escrever_youtube(todos)
        print(f"YouTube: {len(todos)} vídeos no canal, {n} possíveis Zebra Talks novos.")
        if not todos:
            erros += 1
    except Exception as e:
        print("Falha no YouTube:", repr(e), file=sys.stderr)
        erros += 1
    return 1 if erros else 0


if __name__ == "__main__":
    sys.exit(main())
