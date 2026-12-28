import json
import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

from utilidades import salvar_json, separar_ligaduras


FRASES_EXTRAS = [
    {"en": "I am learning French every day", "fr": "J'apprends le français tous les jours"},
    {"en": "Where are you going tonight?", "fr": "Où vas-tu ce soir ?"},
    {"en": "I would like a coffee, please", "fr": "Je voudrais un café, s'il vous plaît"},
    {"en": "We are listening to music", "fr": "Nous écoutons de la musique"},
    {"en": "She loves dancing with her friends", "fr": "Elle adore danser avec ses amis"},
    {"en": "It is a beautiful day", "fr": "C'est une belle journée"},
    {"en": "I don't understand this sentence", "fr": "Je ne comprends pas cette phrase"},
    {"en": "Can you help me?", "fr": "Est-ce que tu peux m'aider ?"},
    {"en": "We will see each other tomorrow", "fr": "Nous nous verrons demain"},
    {"en": "I miss you", "fr": "Tu me manques"},
]


def normalizar_resposta(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", separar_ligaduras(texto or ""))
    texto = "".join(caractere for caractere in texto if not unicodedata.combining(caractere))
    texto = texto.lower().replace("’", "'")
    texto = re.sub(r"[^a-z0-9']+", " ", texto)
    return " ".join(texto.split())


def normalizar_equivalencias_francesas(texto: str) -> str:
    texto = normalizar_resposta(texto)
    texto = re.sub(r"^est ce qu(?:e)?\s+", "", texto)
    texto = re.sub(r"\bne\s+", "", texto)
    texto = re.sub(r"\bn'(?=\w)", "", texto)
    expansoes = {
        "j'": "je ",
        "m'": "me ",
        "t'": "te ",
        "s'": "se ",
        "qu'": "que ",
    }
    for contracao, expansao in expansoes.items():
        texto = re.sub(rf"\b{re.escape(contracao)}(?=\w)", expansao, texto)
    texto = re.sub(
        r"^(peux|veux|vas|es|as|dois|sais|viens)\s+tu\b",
        lambda match: f"tu {match.group(1)}",
        texto,
    )
    return " ".join(texto.split())


def distancia(a: str, b: str) -> int:
    linha = list(range(len(b) + 1))
    for indice_a, letra_a in enumerate(a, 1):
        anterior = linha[0]
        linha[0] = indice_a
        for indice_b, letra_b in enumerate(b, 1):
            atual = linha[indice_b]
            linha[indice_b] = min(
                linha[indice_b] + 1,
                linha[indice_b - 1] + 1,
                anterior + (letra_a != letra_b),
            )
            anterior = atual
    return linha[-1]


def erro_de_digitacao(recebida: str, certa: str) -> bool:
    """Uma letra trocada no meio de palavra longa. Palavra curta, começo e final contam como gramática."""
    return (
        len(certa) >= 5
        and recebida[:1] == certa[:1]
        and recebida[-2:] == certa[-2:]
        and distancia(recebida, certa) <= 1
    )


def so_erros_de_digitacao(recebidas: list[str], certas: list[str]) -> bool:
    """Mesmas palavras, na mesma ordem; só passam poucas letras trocadas em palavras longas."""
    if len(recebidas) != len(certas):
        return False
    diferentes = [(r, c) for r, c in zip(recebidas, certas) if r != c]
    limite = max(1, int(len(" ".join(certas)) * 0.07))
    return len(diferentes) <= limite and all(erro_de_digitacao(r, c) for r, c in diferentes)


def avaliar_resposta(resposta: str, esperado: str) -> dict:
    resposta_normalizada = normalizar_equivalencias_francesas(resposta)
    esperado_normalizado = normalizar_equivalencias_francesas(esperado)
    if not resposta_normalizada or not esperado_normalizado:
        return {"status": "vazio", "similaridade": 0.0, "faltaram": [], "sobraram": []}

    similaridade = SequenceMatcher(None, resposta_normalizada, esperado_normalizado).ratio()
    palavras_resposta = Counter(resposta_normalizada.split())
    palavras_esperadas = Counter(esperado_normalizado.split())
    faltaram = list((palavras_esperadas - palavras_resposta).elements())
    sobraram = list((palavras_resposta - palavras_esperadas).elements())
    total = max(sum(palavras_esperadas.values()), 1)
    precisao_palavras = 1 - (len(faltaram) + len(sobraram)) / total

    recebidas, certas = resposta_normalizada.split(), esperado_normalizado.split()
    # em resposta curta uma letra já muda a palavra: "casado" não é "cansado"
    if recebidas == certas or (len(certas) >= 3 and so_erros_de_digitacao(recebidas, certas)):
        status = "certo"
    elif similaridade >= 0.62 or precisao_palavras >= 0.55:
        status = "quase"
    else:
        status = "errado"

    return {
        "status": status,
        "similaridade": round(similaridade, 3),
        "faltaram": faltaram,
        "sobraram": sobraram,
    }


def explicar_diferenca(resultado: dict) -> str:
    detalhes = []
    if resultado["faltaram"]:
        detalhes.append("faltou: " + ", ".join(resultado["faltaram"]))
    if resultado["sobraram"]:
        detalhes.append("a mais: " + ", ".join(resultado["sobraram"]))
    return " • ".join(detalhes) or "confira a ordem das palavras."


def parece_frances(texto: str) -> bool:
    normalizado = normalizar_resposta(texto)
    palavras = normalizado.split()
    if not palavras:
        return False

    marcadores_franceses = {
        "au", "aux", "avec", "ce", "ces", "dans", "de", "des", "du", "elle", "en",
        "est", "et", "il", "je", "la", "le", "les", "mais", "me", "mes", "moi", "mon",
        "ne", "nous", "on", "ou", "pas", "pour", "que", "qui", "se", "si", "son", "sur",
        "ta", "te", "tes", "toi", "ton", "tout", "tu", "un", "une", "vous", "y",
    }
    marcadores_ingleses = {
        "a", "and", "are", "baby", "but", "can", "come", "do", "don't", "for", "girl",
        "got", "have", "i", "i'm", "in", "is", "it", "love", "me", "my", "not", "of", "on",
        "right", "the", "this", "to", "wanna", "want", "we", "what", "you", "your",
    }
    frances = sum(palavra in marcadores_franceses for palavra in palavras)
    ingles = sum(palavra in marcadores_ingleses for palavra in palavras)
    frances += sum(bool(re.match(r"^(?:j|l|d|c|n|m|t|s|qu)'", palavra)) for palavra in palavras)
    frances += sum(caractere in "àâçéèêëîïôùûüÿœ" for caractere in (texto or "").lower())
    return frances > ingles if ingles else True


def indices_validos_para_ditado(linhas: list[dict], duracao_audio: float = 0.0) -> list[int]:
    validos = []
    for indice, linha in enumerate(linhas):
        if duracao_audio and linha["tempo"] >= duracao_audio:
            continue
        palavras = normalizar_resposta(linha.get("fr", "")).split()
        if 2 <= len(palavras) <= 18 and parece_frances(linha.get("fr", "")):
            validos.append(indice)
    return validos


def exercicios_ingles_para_frances(linhas: list[dict] | None = None) -> list[dict]:
    exercicios = []
    vistos = set()
    for linha in linhas or []:
        ingles = (linha.get("en") or "").strip()
        frances = (linha.get("fr") or "").strip()
        chave = (normalizar_resposta(ingles), normalizar_resposta(frances))
        if (
            ingles
            and frances
            and ingles != frances
            and parece_frances(frances)
            and 2 <= len(normalizar_resposta(frances).split()) <= 18
            and chave not in vistos
        ):
            vistos.add(chave)
            exercicios.append({"en": ingles, "fr": frances, "origem": "música"})

    for frase in FRASES_EXTRAS:
        chave = (normalizar_resposta(frase["en"]), normalizar_resposta(frase["fr"]))
        if chave not in vistos:
            vistos.add(chave)
            exercicios.append({**frase, "origem": "prática"})
    return exercicios


def fim_do_trecho(linhas: list[dict], indice: int, duracao_audio: float = 0.0) -> float:
    inicio = float(linhas[indice]["tempo"])
    if indice + 1 < len(linhas):
        proximo = float(linhas[indice + 1]["tempo"])
        # depois da frase pode vir um solo longo: 6 s + 1,5 s por palavra cobre até verso bem lento
        maximo = inicio + 6 + 1.5 * len(linhas[indice].get("fr", "").split())
        return min(max(inicio + 1.2, proximo - 0.08), maximo)
    if duracao_audio:
        return min(duracao_audio, inicio + 8.0)
    return inicio + 6.0


class ProgressoEstudo:
    """Palavras acertadas e pontos fracos, guardados entre uma sessão e outra."""

    def __init__(self, caminho: str | Path):
        self.caminho = Path(caminho)
        try:
            salvo = json.loads(self.caminho.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            salvo = {}
        if not isinstance(salvo, dict):
            salvo = {}
        self.palavras = salvo.get("palavras", {})
        self.frases = salvo.get("frases", {})

    def _registrar(self, grupo: dict, chave: str, acertou: bool, dados: dict) -> None:
        item = grupo.setdefault(chave, {"erros": 0})
        item.update(dados, revisar=not acertou)
        item["erros"] += not acertou
        try:
            salvar_json(self.caminho, {"palavras": self.palavras, "frases": self.frases})
        except OSError as erro:
            print(f"não consegui salvar o progresso: {erro}", flush=True)

    def registrar_palavra(self, palavra: str, idioma: str, traducao: str, musica: str, acertou: bool) -> None:
        dados = {"palavra": palavra, "idioma": idioma, "traducao": traducao, "musica": musica}
        self._registrar(self.palavras, f"{idioma}:{palavra}", acertou, dados)

    def registrar_frase(self, linha: dict, acertou: bool) -> None:
        if acertou and linha["fr"] not in self.frases:
            return  # frase só entra na revisão depois de um erro
        dados = {campo: linha.get(campo) or "" for campo in ("fr", "pt", "en")}
        self._registrar(self.frases, linha["fr"], acertou, dados)

    def aprendidas(self, idioma: str) -> list[dict]:
        itens = [p for p in self.palavras.values() if p["idioma"] == idioma and not p["revisar"]]
        return sorted(itens, key=lambda p: p["palavra"])

    def palavras_fracas(self, idioma: str) -> list[dict]:
        itens = [p for p in self.palavras.values() if p["idioma"] == idioma and p["revisar"]]
        return sorted(itens, key=lambda p: -p["erros"])

    def frases_fracas(self) -> list[dict]:
        return sorted((f for f in self.frases.values() if f["revisar"]), key=lambda f: -f["erros"])
