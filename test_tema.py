import unittest

import flet as ft

from main import PALETA, trocar_cores

CLARO_PARA_ESCURO = {
    PALETA["claro"][chave]: PALETA["escuro"][chave]
    for chave in PALETA["claro"] if PALETA["claro"][chave] != PALETA["escuro"][chave]
}


class TemaTest(unittest.TestCase):
    def test_troca_cores_aninhadas_sem_perder_o_que_foi_digitado(self):
        campo = ft.TextField(value="je suis", fill_color=PALETA["claro"]["palavra_clicavel"])
        cartao = ft.Container(
            bgcolor=PALETA["claro"]["cartao"],
            border=ft.Border.all(1, PALETA["claro"]["cartao_claro"]),
            shadow=ft.BoxShadow(color=PALETA["claro"]["sombra"]),
            content=ft.Column([ft.Text("oi", color=PALETA["claro"]["texto_principal"]), campo]),
        )
        borda_antiga = cartao.border
        trocar_cores(cartao, CLARO_PARA_ESCURO)

        self.assertEqual(PALETA["escuro"]["cartao"], cartao.bgcolor)
        self.assertEqual(PALETA["escuro"]["cartao_claro"], cartao.border.left.color)
        self.assertIsNot(borda_antiga, cartao.border)
        self.assertEqual(PALETA["escuro"]["sombra"], cartao.shadow.color)
        self.assertEqual(PALETA["escuro"]["texto_principal"], cartao.content.controls[0].color)
        self.assertEqual(PALETA["escuro"]["palavra_clicavel"], campo.fill_color)
        self.assertIs(campo, cartao.content.controls[1])
        self.assertEqual("je suis", campo.value)

    def test_controle_congelado_pelo_flet_nao_derruba_a_troca(self):
        congelado = ft.Text("oi", color=PALETA["claro"]["texto_principal"])
        congelado._frozen = True
        trocar_cores(ft.Column([congelado]), CLARO_PARA_ESCURO)
        self.assertEqual(PALETA["claro"]["texto_principal"], congelado.color)


if __name__ == "__main__":
    unittest.main()
