import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import utilidades
from criar_musica import analisar_texto_lrc, montar_vocabulario, traduzir_linhas
from utilidades import (
    carregar_lista_de_musicas,
    encontrar_indice_da_linha_atual,
    escolher_letra,
    excluir_pasta_da_musica,
    pastas_pendentes,
    vocabulario_conhecido,
    salvar_json,
)


class ArquivosDeMusicaTest(unittest.TestCase):
    def setUp(self):
        temporaria = tempfile.TemporaryDirectory()
        self.addCleanup(temporaria.cleanup)
        self.raiz = Path(temporaria.name)

    def criar(self, nome: str, letra: str | None = '{"titulo": "x", "linhas": []}') -> Path:
        pasta = self.raiz / nome
        pasta.mkdir()
        (pasta / "audio.mp3").write_bytes(b"mp3")
        if letra is not None:
            (pasta / "letra.json").write_text(letra, encoding="utf-8")
        return pasta

    def test_letra_corrompida_nao_impede_as_outras_de_carregar(self):
        self.criar("boa")
        self.criar("ruim", '{"titulo": "x", "lin')
        with patch.object(utilidades, "PASTA_MUSICAS", self.raiz), patch("builtins.print"):
            self.assertEqual(["boa"], [m["pasta"].name for m in carregar_lista_de_musicas()])

    def test_falha_ao_gravar_preserva_o_arquivo_anterior(self):
        caminho = self.raiz / "letra.json"
        salvar_json(caminho, {"titulo": "é"})
        with self.assertRaises(TypeError):
            salvar_json(caminho, {"titulo": "novo", "ruim": object()})
        self.assertEqual({"titulo": "é"}, json.loads(caminho.read_text(encoding="utf-8")))

    def test_excluir_apaga_a_pasta_inteira(self):
        pasta = self.criar("musica")
        self.assertTrue(excluir_pasta_da_musica(pasta))
        self.assertFalse(pasta.exists())

    def test_audio_em_uso_mantem_a_letra(self):
        pasta = self.criar("musica")
        with patch.object(Path, "unlink", side_effect=PermissionError), patch("builtins.print"):
            self.assertFalse(excluir_pasta_da_musica(pasta))
        self.assertTrue((pasta / "letra.json").exists())

    def test_pendente_e_so_a_musica_do_link_sem_letra(self):
        self.criar("Angèle - Amour, Haine & Danger", letra=None)
        self.criar("Stromae - Meltdown", letra=None)
        self.criar("Angèle - Flou")
        link = [{"artist": "Angèle", "name": "Amour, Haine & Danger"}, {"artist": "Angèle", "name": "Flou"}]
        self.assertEqual({"Angèle - Amour, Haine & Danger"}, pastas_pendentes(self.raiz, link))



class LetraTest(unittest.TestCase):
    def test_lrc_repete_refrao_e_aceita_tempo_sem_fracao(self):
        linhas = analisar_texto_lrc("[ar:Alguém]\n[00:10.00][01:10.50]refrain\n[00:12]sans fraction\n[00:14.5]un chiffre")
        self.assertEqual(
            [(10.0, "refrain"), (12.0, "sans fraction"), (14.5, "un chiffre"), (70.5, "refrain")],
            [(linha["tempo"], linha["fr"]) for linha in linhas],
        )

    def test_lrc_troca_cirilico_disfarcado_mas_preserva_russo(self):
        linhas = analisar_texto_lrc("[00:01.00]j\u0435 veux\n[00:02.00]\u043f\u0440\u0438\u0432\u0435\u0442")
        self.assertEqual(["je veux", "\u043f\u0440\u0438\u0432\u0435\u0442"], [linha["fr"] for linha in linhas])

    def test_vocabulario_reaproveita_a_traducao_mais_usada(self):
        def musica(pt, en):
            return {"vocabulario": {"mais": {"pt": pt, "en": en}, "vide": {"pt": "vazio", "en": ""}}}
        conhecidas = vocabulario_conhecido([musica("mas", "but"), musica("mais", "more"), musica("mas", "but")])
        self.assertEqual({"mais": {"pt": "mas", "en": "but"}}, conhecidas)
        with patch("criar_musica.tentar_traduzir", return_value="novo") as traduzir:
            vocabulario = montar_vocabulario([{"fr": "mais oui"}], True, conhecidas)
        self.assertEqual({"mais": {"pt": "mas", "en": "but"}, "oui": {"pt": "novo", "en": "novo"}}, vocabulario)
        self.assertEqual(2, traduzir.call_count)

    def test_refrao_repetido_e_traduzido_uma_vez(self):
        linhas = [{"fr": "la la"}, {"fr": "oui"}, {"fr": "la la"}]
        with patch("criar_musica.tentar_traduzir", side_effect=lambda t, i: f"{t}-{i}") as traduzir:
            traduzir_linhas(linhas, True)
        self.assertEqual(4, traduzir.call_count)
        self.assertEqual({"fr": "la la", "pt": "la la-pt", "en": "la la-en"}, linhas[2])

    def test_nenhuma_linha_e_atual_antes_do_primeiro_verso(self):
        linhas = [{"tempo": 7.9}, {"tempo": 12.0}]
        self.assertEqual([-1, 0, 1], [encontrar_indice_da_linha_atual(linhas, t) for t in (0.0, 7.9, 99.0)])

    def test_escolhe_versao_com_duracao_do_audio(self):
        versoes = [
            {"duration": 189, "syncedLyrics": None},
            {"duration": 265, "syncedLyrics": "clipe"},
            {"duration": 190, "syncedLyrics": "album"},
        ]
        self.assertEqual("album", escolher_letra(versoes, 189.5))
        self.assertEqual("clipe", escolher_letra(versoes))
        self.assertIsNone(escolher_letra([]))


if __name__ == "__main__":
    unittest.main()
