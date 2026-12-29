import json
import re
import shutil
import unicodedata
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

from mutagen.mp3 import MP3

PASTA_MUSICAS = Path(__file__).parent / "musicas"
URL_BUSCA_LRCLIB = "https://lrclib.net/api/search"


def carregar_lista_de_musicas() -> list[dict]:
    lista_de_musicas = []

    if not PASTA_MUSICAS.exists():
        return lista_de_musicas

    for indice, pasta_da_musica in enumerate(sorted(PASTA_MUSICAS.iterdir())):
        arquivo_letra = pasta_da_musica / "letra.json"
        if not arquivo_letra.exists():
            continue

        try:
            dados_da_musica = json.loads(arquivo_letra.read_text(encoding="utf-8"))
        except (OSError, ValueError) as erro:
            print(f"letra.json ilegível, pulando {pasta_da_musica.name}: {erro}", flush=True)
            continue

        arquivo_audio = pasta_da_musica / dados_da_musica.get("arquivo_audio", "audio.mp3")
        audio_existe = arquivo_audio.exists()

        caminho_audio_relativo = arquivo_audio.relative_to(PASTA_MUSICAS).as_posix() if audio_existe else None

        lista_de_musicas.append({
            "caminho_do_json": str(arquivo_letra.resolve()),
            "pasta": pasta_da_musica,
            "titulo": dados_da_musica.get("titulo", pasta_da_musica.name),
            "artista": dados_da_musica.get("artista", ""),
            "caminho_audio": caminho_audio_relativo,
            "caminho_audio_absoluto": str(arquivo_audio.resolve()) if audio_existe else None,
            "linhas": dados_da_musica.get("linhas", []),
            "vocabulario": dados_da_musica.get("vocabulario", {}),
            "favorito": dados_da_musica.get("favorito", False),
            "ordem": dados_da_musica.get("ordem", indice),
        })

    return lista_de_musicas


def vocabulario_conhecido(musicas: list[dict]) -> dict:
    """A tradução mais usada de cada palavra que já tem pt e en em alguma música."""
    contagem = {}
    for musica in musicas:
        for palavra, entrada in musica["vocabulario"].items():
            if entrada.get("pt") and entrada.get("en"):
                contagem.setdefault(palavra, Counter())[(entrada["pt"], entrada["en"])] += 1
    return {
        palavra: dict(zip(("pt", "en"), opcoes.most_common(1)[0][0])) for palavra, opcoes in contagem.items()
    }


def salvar_json(caminho: str | Path, dados: dict) -> None:
    """Grava num temporário e troca no fim, pra nunca deixar o arquivo pela metade."""
    caminho = Path(caminho)
    temporario = caminho.with_name(caminho.name + ".tmp")
    with open(temporario, "w", encoding="utf-8") as arquivo:
        json.dump(dados, arquivo, ensure_ascii=False, indent=2)
    temporario.replace(caminho)


def excluir_pasta_da_musica(pasta: Path) -> bool:
    """Apaga a letra por último: se o áudio estiver em uso, a música continua inteira na lista."""
    try:
        for item in pasta.iterdir():
            if item.is_file() and item.name != "letra.json":
                item.unlink()
        shutil.rmtree(pasta)
    except OSError as erro:
        print(f"não consegui excluir {pasta.name}: {erro}", flush=True)
        return False
    return True


def pastas_pendentes(pasta_musicas: Path, musicas_do_spotdl: list[dict]) -> set[str]:
    """Pastas que já têm o áudio de uma dessas músicas, mas ficaram sem letra.json."""
    def simplificar(nome: str) -> str:
        return re.sub(r"[\W_]+", "", normalizar_para_comparar(nome))

    nomes = {simplificar(f"{m.get('artist', '')} - {m.get('name', '')}") for m in musicas_do_spotdl}
    return {
        p.name for p in pasta_musicas.iterdir()
        if (p / "audio.mp3").exists() and not (p / "letra.json").exists() and simplificar(p.name) in nomes
    }


def salvar_vocabulario_no_arquivo(caminho_do_json: str, vocabulario: dict) -> None:
    with open(caminho_do_json, encoding="utf-8") as arquivo:
        dados_da_musica = json.load(arquivo)

    dados_da_musica["vocabulario"] = vocabulario

    salvar_json(caminho_do_json, dados_da_musica)


def salvar_metadados_no_arquivo(caminho_do_json: str, **campos) -> None:
    with open(caminho_do_json, encoding="utf-8") as arquivo:
        dados_da_musica = json.load(arquivo)

    dados_da_musica.update(campos)

    salvar_json(caminho_do_json, dados_da_musica)


def encontrar_indice_da_linha_atual(linhas: list[dict], tempo_atual_segundos: float) -> int:
    indice_encontrado = -1  # antes do primeiro verso ainda não há linha atual

    for indice, linha in enumerate(linhas):
        if linha["tempo"] <= tempo_atual_segundos:
            indice_encontrado = indice
        else:
            break

    return indice_encontrado


def dividir_linha_em_palavras(texto: str) -> list[str]:
    return [pedaco for pedaco in texto.split(" ") if pedaco]


def normalizar_chave_de_palavra(palavra: str) -> str:
    return re.sub(r"^[^\wÀ-ÖØ-öø-ÿ]+|[^\wÀ-ÖØ-öø-ÿ]+$", "", palavra, flags=re.UNICODE).lower()


def separar_ligaduras(texto: str) -> str:
    """œ e æ não se decompõem com unicodedata: sem isso, 'coeur' nunca bate com 'cœur'."""
    return texto.replace("œ", "oe").replace("Œ", "Oe").replace("æ", "ae").replace("Æ", "Ae")


def normalizar_para_comparar(texto: str) -> str:
    texto_sem_acento = unicodedata.normalize("NFKD", separar_ligaduras(texto).strip().lower())
    texto_sem_acento = "".join(c for c in texto_sem_acento if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texto_sem_acento).strip()


def formatar_tempo(segundos: float) -> str:
    segundos_inteiros = int(segundos)
    minutos = segundos_inteiros // 60
    resto_segundos = segundos_inteiros % 60
    return f"{minutos:02d}:{resto_segundos:02d}"


def extrair_titulo_e_artista(nome_pasta: str) -> tuple[str, str]:
    if " - " in nome_pasta:
        partes = nome_pasta.split(" - ", 1)
        return partes[1].strip(), partes[0].strip()

    titulo_limpo = nome_pasta.replace("-", " ").replace("_", " ").title()
    return titulo_limpo, ""


def duracao_do_audio(caminho: Path) -> float:
    try:
        return MP3(caminho).info.length
    except Exception:
        return 0.0


def escolher_letra(resultados: list[dict], duracao: float = 0.0) -> str | None:
    """Entre várias versões da mesma música, a letra certa é a que tem a duração mais próxima do áudio."""
    com_letra = [r for r in resultados if r.get("syncedLyrics")]
    if not com_letra:
        return None
    if duracao:
        com_letra.sort(key=lambda r: abs((r.get("duration") or 0) - duracao))
    return com_letra[0]["syncedLyrics"]


def buscar_letra_sincronizada(titulo: str, artista: str, duracao: float = 0.0) -> str | None:
    parametros = urllib.parse.urlencode({"track_name": titulo, "artist_name": artista})
    url = f"{URL_BUSCA_LRCLIB}?{parametros}"
    requisicao = urllib.request.Request(url, headers={"User-Agent": "frenchlingo/1.0"})

    try:
        with urllib.request.urlopen(requisicao, timeout=15) as resposta:
            letra = escolher_letra(json.loads(resposta.read().decode("utf-8")), duracao)
            if letra:
                return letra
    except Exception:
        pass

    try:
        query_simples = urllib.parse.urlencode({"q": f"{titulo} {artista}"})
        url_simples = f"{URL_BUSCA_LRCLIB}?{query_simples}"
        req_simples = urllib.request.Request(url_simples, headers={"User-Agent": "frenchlingo/1.0"})
        with urllib.request.urlopen(req_simples, timeout=15) as resposta:
            letra = escolher_letra(json.loads(resposta.read().decode("utf-8")), duracao)
            if letra:
                return letra
    except Exception:
        pass

    return None
