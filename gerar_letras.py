import json
import sys
from pathlib import Path

from criar_musica import (
    analisar_texto_lrc,
    montar_vocabulario,
    tentar_traduzir,
)
from utilidades import buscar_letra_sincronizada, duracao_do_audio, extrair_titulo_e_artista, salvar_json

PASTA_MUSICAS = Path(__file__).parent / "musicas"


def ja_tem_letra(caminho_json: Path) -> bool:
    try:
        return bool(json.loads(caminho_json.read_text(encoding="utf-8")).get("linhas"))
    except (OSError, ValueError):
        return False


def processar_todas_as_pastas(traduzir_automaticamente: bool = False):
    if not PASTA_MUSICAS.exists():
        print("pasta 'musicas' não encontrada.")
        return

    pastas = [p for p in PASTA_MUSICAS.iterdir() if p.is_dir()]
    print(f"{len(pastas)} pastas em 'musicas/'. buscando letras...\n")

    for pasta in pastas:
        caminho_json = pasta / "letra.json"

        if ja_tem_letra(caminho_json):
            print(f"{pasta.name} já tem letra.json, pulando.")
            continue

        titulo, artista = extrair_titulo_e_artista(pasta.name)
        print(f"buscando '{titulo}' ({artista})...")

        texto_lrc = buscar_letra_sincronizada(titulo, artista, duracao_do_audio(pasta / "audio.mp3"))

        if not texto_lrc:
            print(f"   não encontrei letra sincronizada pra '{titulo}'.")
            continue

        linhas = analisar_texto_lrc(texto_lrc)
        for linha in linhas:
            linha["pt"] = tentar_traduzir(linha["fr"], "pt") if traduzir_automaticamente else ""
            linha["en"] = tentar_traduzir(linha["fr"], "en") if traduzir_automaticamente else ""

        vocabulario = montar_vocabulario(linhas, traduzir_automaticamente)
        print(f"   achei {len(linhas)} linhas.")

        dados = {
            "titulo": titulo,
            "artista": artista,
            "arquivo_audio": "audio.mp3",
            "linhas": linhas,
            "vocabulario": vocabulario,
        }

        salvar_json(caminho_json, dados)

        print(f"   salvo em: {caminho_json}\n")

    print("pronto.")


if __name__ == "__main__":
    traduzir = "--com-traducao" in sys.argv
    processar_todas_as_pastas(traduzir_automaticamente=traduzir)