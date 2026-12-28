import tempfile
import unittest
from pathlib import Path

from estudo import (
    ProgressoEstudo,
    avaliar_resposta,
    exercicios_ingles_para_frances,
    explicar_diferenca,
    fim_do_trecho,
    indices_validos_para_ditado,
    normalizar_resposta,
    normalizar_equivalencias_francesas,
    parece_frances,
)


class EstudoTest(unittest.TestCase):
    def test_normaliza_acentos_pontuacao_e_espacos(self):
        self.assertEqual(normalizar_resposta("  Évidemment,  j’aime! "), "evidemment j'aime")

    def test_resposta_exata_sem_acentos_e_certa(self):
        resultado = avaliar_resposta("je t'aime deja", "Je t’aime déjà")
        self.assertEqual(resultado["status"], "certo")

    def test_ligadura_pode_ser_escrita_separada(self):
        self.assertEqual(avaliar_resposta("mon coeur", "Mon cœur")["status"], "certo")

    def test_resposta_parcial_mostra_palavras_ausentes(self):
        resultado = avaliar_resposta("je veux des fleurs", "je veux toujours des fleurs")
        self.assertEqual(resultado["status"], "quase")
        self.assertEqual(resultado["faltaram"], ["toujours"])

    def test_troca_de_sentido_nunca_e_certa(self):
        for resposta, certa in (
            ("Je ne veux partir avec toi ce soir", "Je ne veux pas partir avec toi ce soir"),
            ("J'ai vu que la rap est à la mode", "J'ai vu que le rap est à la mode"),
            ("tous les jours j'apprends le français", "J'apprends le français tous les jours"),
            ("casado", "cansado"),
        ):
            self.assertNotEqual("certo", avaliar_resposta(resposta, certa)["status"], resposta)

    def test_tolera_uma_letra_trocada_em_palavra_longa(self):
        self.assertEqual("certo", avaliar_resposta("la semane prochaine", "la semaine prochaine")["status"])

    def test_explica_quando_so_a_ordem_esta_errada(self):
        resultado = avaliar_resposta("fleurs des veux je", "je veux des fleurs")
        self.assertEqual("quase", resultado["status"])
        self.assertIn("ordem", explicar_diferenca(resultado))

    def test_trecho_do_ditado_para_antes_de_um_solo_longo(self):
        linhas = [{"fr": "Je veux des fleurs", "tempo": 10.0}, {"fr": "Encore", "tempo": 100.0}]
        self.assertEqual(22.0, fim_do_trecho(linhas, 0))

    def test_resposta_distante_e_errada(self):
        self.assertEqual(avaliar_resposta("bonjour", "je veux des fleurs")["status"], "errado")

    def test_filtra_linhas_ruins_para_ditado(self):
        linhas = [{"fr": "Ah"}, {"fr": "Je veux des fleurs"}, {"fr": "Bring me flowers"}, {"fr": ""}]
        self.assertEqual(indices_validos_para_ditado(linhas), [1])

    def test_ditado_ignora_linhas_depois_do_fim_do_audio(self):
        linhas = [{"fr": "Je veux des fleurs", "tempo": 5.0}, {"fr": "Tu veux des fleurs", "tempo": 90.0}]
        self.assertEqual(indices_validos_para_ditado(linhas, 60.0), [0])

    def test_detecta_idioma_de_trechos_mistos(self):
        self.assertTrue(parece_frances("C'est juste que j'aime ta fleur"))
        self.assertFalse(parece_frances("Bring your sweat to my bed tonight"))

    def test_fim_do_trecho_usa_proxima_linha(self):
        linhas = [{"tempo": 3.0}, {"tempo": 6.0}]
        self.assertAlmostEqual(fim_do_trecho(linhas, 0), 5.92)

    def test_exercicios_usam_traducao_ingles_frances_e_ignoram_linha_inglesa(self):
        linhas = [
            {"en": "I want flowers", "fr": "Je veux des fleurs"},
            {"en": "Bring me flowers", "fr": "Bring me flowers"},
        ]
        exercicios = exercicios_ingles_para_frances(linhas)
        self.assertIn({"en": "I want flowers", "fr": "Je veux des fleurs", "origem": "música"}, exercicios)
        self.assertNotIn({"en": "Bring me flowers", "fr": "Bring me flowers", "origem": "música"}, exercicios)

    def test_traducao_aceita_erro_de_acento(self):
        resultado = avaliar_resposta("Ou vas tu ce soir", "Où vas-tu ce soir ?")
        self.assertEqual(resultado["status"], "certo")

    def test_traducao_aceita_pergunta_informal_sem_est_ce_que(self):
        resultado = avaliar_resposta("Tu peux m'aider ?", "Est-ce que tu peux m'aider ?")
        self.assertEqual(resultado["status"], "certo")

    def test_traducao_aceita_frances_falado_sem_ne(self):
        resultado = avaliar_resposta("Je sais pas", "Je ne sais pas")
        self.assertEqual(resultado["status"], "certo")

    def test_normaliza_pergunta_com_inversao(self):
        self.assertEqual(
            normalizar_equivalencias_francesas("Peux-tu m'aider ?"),
            normalizar_equivalencias_francesas("Est-ce que tu peux m'aider ?"),
        )



class ProgressoEstudoTest(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.arquivo = Path(pasta.name) / "progresso.json"
        self.progresso = ProgressoEstudo(self.arquivo)

    def test_palavra_errada_vira_ponto_fraco_ate_acertar(self):
        self.progresso.registrar_palavra("coeur", "pt", "coração", "Santé", False)
        reaberto = ProgressoEstudo(self.arquivo)
        self.assertEqual(["coeur"], [p["palavra"] for p in reaberto.palavras_fracas("pt")])
        self.assertEqual([], reaberto.palavras_fracas("en"))
        self.assertEqual([], reaberto.aprendidas("pt"))
        reaberto.registrar_palavra("coeur", "pt", "coração", "Santé", True)
        self.assertEqual([], reaberto.palavras_fracas("pt"))
        self.assertEqual(["coração"], [p["traducao"] for p in ProgressoEstudo(self.arquivo).aprendidas("pt")])

    def test_frase_so_entra_depois_de_um_erro(self):
        linha = {"fr": "Je veux", "en": "I want", "tempo": 3.0}
        self.progresso.registrar_frase(linha, True)
        self.assertEqual({}, self.progresso.frases)
        self.progresso.registrar_frase(linha, False)
        self.assertEqual([1], [f["erros"] for f in self.progresso.frases_fracas()])
        self.progresso.registrar_frase(linha, True)
        self.assertEqual([], self.progresso.frases_fracas())

    def test_arquivo_corrompido_comeca_do_zero(self):
        self.arquivo.write_text("{", encoding="utf-8")
        self.assertEqual([], ProgressoEstudo(self.arquivo).aprendidas("pt"))


if __name__ == "__main__":
    unittest.main()
