#!/usr/bin/env python3
"""Acrescenta ao zebra-talk/README.md os episódios do Zebra Talks que já foram ao ar.

Como reconhece um episódio novo:
  - é uma live da aba "Ao vivo" do canal mais nova que o episódio mais recente já listado,
    e o título não é de outra série (workshop, call, Zcon etc.); ou
  - tem "Zebra Talk" no título, em qualquer aba.

Só entra na lista depois que a live terminou. Lives agendadas ficam para a próxima execução,
e linhas marcadas como "(agendado)" no README ganham a data real quando o episódio vai ao ar.
Se a página do vídeo não puder ser lida, o vídeo vai para zebra-talk/novos-candidatos.md para
conferência manual.
"""
import json
import re
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

CANAL = "https://www.youtube.com/@zcashbrasil"
RAIZ = Path(__file__).resolve().parent.parent
README = RAIZ / "zebra-talk" / "README.md"
CANDIDATOS = RAIZ / "zebra-talk" / "novos-candidatos.md"

AUTORIA = "[Amanda Camargo](https://github.com/AAmandita)"
DESIGN = "Iogy"

BRASILIA = timezone(timedelta(hours=-3))
OUTRAS_SERIES = re.compile(
    r"workshop|insider|protocol study|engineering|\bcall\b|zcon|tutorial|how to|akkadu|arborist",
    re.I,
)
CABECALHOS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}


def listar(aba):
    saida = subprocess.run(
        ["yt-dlp", "--flat-playlist", "--dump-json", "--no-warnings", f"{CANAL}/{aba}"],
        capture_output=True, text=True,
    )
    itens = []
    for linha in saida.stdout.splitlines():
        try:
            v = json.loads(linha)
        except json.JSONDecodeError:
            continue
        if v.get("id"):
            itens.append(v)
    return itens


def data_em_texto(html):
    """Reserva para quando o YouTube esconde os dados da live (comum nos servidores do GitHub):
    lê o texto de data da página, como "Streamed live on Dec 9, 2026" ou "Scheduled for ..."."""
    m = re.search(r'"dateText":\{"simpleText":"([^"]+)"', html)
    if not m:
        return None
    texto = m.group(1)
    if re.search(r"scheduled|started streaming|premieres", texto, re.I):
        return ("agendado", None)
    dia = re.search(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4})", texto)
    if dia:
        return ("ao_ar", datetime.strptime(" ".join(dia.groups()), "%b %d %Y"))
    if re.search(r"streamed live .*ago", texto, re.I):
        n = re.search(r"(\d+) (minute|hour)", texto)
        if n:
            atras = timedelta(**{n.group(2) + "s": int(n.group(1))})
            return ("ao_ar", datetime.now(BRASILIA) - atras)
    return None


def detalhes(video_id):
    """Lê a página do vídeo. Devolve ("ao_ar", data) quando a live já terminou,
    ("agendado", None) quando ainda não, ou None se não deu para ler."""
    req = urllib.request.Request(f"https://www.youtube.com/watch?v={video_id}&hl=en", headers=CABECALHOS)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            html = r.read().decode("utf-8", "replace")
    except Exception as e:
        print(f"{video_id}: página não lida ({e!r})", file=sys.stderr)
        return None
    live = re.search(r'"liveBroadcastDetails":\{([^}]*)\}', html)
    if live:
        if '"endTimestamp"' not in live.group(1):
            return ("agendado", None)
        inicio = re.search(r'"startTimestamp":"([^"]+)"', live.group(1))
        if inicio:
            return ("ao_ar", datetime.fromisoformat(inicio.group(1)).astimezone(BRASILIA))
    reserva = data_em_texto(html)
    if reserva:
        return reserva
    envio = re.search(r'"uploadDate":"([^"]+)"', html)
    if envio:
        return ("ao_ar", datetime.fromisoformat(envio.group(1)).astimezone(BRASILIA))
    print(f"{video_id}: página sem data", file=sys.stderr)
    return None


def ids_no_texto(texto):
    return re.findall(r"(?:watch\?v=|live/)([A-Za-z0-9_-]{11})", texto)


def celula(texto):
    return (texto or "").replace("|", "/").replace("\n", " ").strip()


def linha_episodio(data, titulo, video_id):
    return (f"| {data:%d/%m} | {celula(titulo)} | {AUTORIA} | {DESIGN} | "
            f"[YouTube](https://www.youtube.com/watch?v={video_id}) |")


def inserir_no_ano(texto, ano, linha):
    """Acrescenta a linha ao fim da tabela do ano, criando a seção do ano se preciso."""
    secao = re.search(rf"^## {ano}\n", texto, re.M)
    if not secao:
        cabecalho = (f"## {ano}\n\n| Data | Tema e convidado | Autoria e apresentação | "
                     f"Design e edição | Link |\n| --- | --- | --- | --- | --- |\n{linha}\n\n")
        obs = texto.find("## Observação")
        return texto[:obs] + cabecalho + texto[obs:] if obs >= 0 else texto + "\n" + cabecalho
    linhas = texto[secao.end():].split("\n")
    i = 0
    while i < len(linhas) and not linhas[i].startswith("|"):
        i += 1
    while i < len(linhas) and linhas[i].startswith("|"):
        i += 1
    linhas.insert(i, linha)
    return texto[:secao.end()] + "\n".join(linhas)


def atualizar_agendados(texto):
    """Troca "(agendado)" pela data real quando o episódio já foi ao ar."""
    mudou, falhas = 0, 0
    for linha in [l for l in texto.splitlines() if l.startswith("|") and "agendado" in l]:
        ids = ids_no_texto(linha)
        if not ids:
            continue
        info = detalhes(ids[0])
        if info is None:
            falhas += 1
        elif info[0] == "ao_ar":
            colunas = linha.split("|")
            colunas[1] = f" {info[1]:%d/%m} "
            texto = texto.replace(linha, "|".join(colunas))
            mudou += 1
    return texto, mudou, falhas


def main():
    texto = README.read_text(encoding="utf-8")
    conhecidos = set(ids_no_texto(texto))

    lives = listar("streams")
    videos = listar("videos")
    if not lives and not videos:
        print("YouTube: não foi possível listar o canal.", file=sys.stderr)
        return 1

    # Lives mais novas que o episódio mais recente já listado (a aba vem do mais novo ao mais antigo).
    novos = []
    for v in lives:
        if v["id"] in conhecidos:
            break
        if not OUTRAS_SERIES.search(v.get("title") or ""):
            novos.append(v)
    for v in lives + videos:
        if (v["id"] not in conhecidos and v not in novos
                and re.search(r"zebra\s*talk", v.get("title") or "", re.I)):
            novos.append(v)

    acrescentados, agendados, sem_leitura = [], [], []
    for v in reversed(novos):  # do mais antigo para o mais novo
        info = detalhes(v["id"])
        if info is None:
            sem_leitura.append(v)
        elif info[0] == "agendado":
            agendados.append(v)
        else:
            texto = inserir_no_ano(texto, info[1].year, linha_episodio(info[1], v.get("title"), v["id"]))
            acrescentados.append(v)

    texto, datados, falhas = atualizar_agendados(texto)
    README.write_text(texto, encoding="utf-8")

    if sem_leitura:
        CANDIDATOS.write_text(
            "# Possíveis Zebra Talks novos\n\n"
            "Não foi possível ler a data destes vídeos. Confira e passe os que forem episódios "
            "para o [README](README.md).\n\n| Título | Link |\n|---|---|\n"
            + "\n".join(f"| {celula(v.get('title'))} | [YouTube](https://www.youtube.com/watch?v={v['id']}) |"
                        for v in sem_leitura) + "\n",
            encoding="utf-8",
        )
    else:
        CANDIDATOS.unlink(missing_ok=True)

    print(f"YouTube: {len(lives)} lives e {len(videos)} vídeos no canal.")
    print(f"Episódios acrescentados: {len(acrescentados)}" +
          "".join(f"\n  - {v.get('title')}" for v in acrescentados))
    print(f"Agendados (entram depois que forem ao ar): {len(agendados)}" +
          "".join(f"\n  - {v.get('title')}" for v in agendados))
    print(f"Agendados no README que ganharam data: {datados} (não lidos: {falhas})")
    print(f"Sem leitura, para conferir à mão: {len(sem_leitura)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
