import asyncio
import dataclasses
import json
import os
import random
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

import flet as ft
import pygame
from mutagen.id3 import ID3

from criar_musica import analisar_texto_lrc, montar_vocabulario, tentar_traduzir, traduzir_linhas
from defi_desktop import PainelDefi
from estudo import (
    ProgressoEstudo,
    avaliar_resposta,
    exercicios_ingles_para_frances,
    explicar_diferenca,
    fim_do_trecho,
    indices_validos_para_ditado,
)
from utilidades import (
    PASTA_MUSICAS,
    buscar_letra_sincronizada,
    carregar_lista_de_musicas,
    dividir_linha_em_palavras,
    duracao_do_audio,
    encontrar_indice_da_linha_atual,
    excluir_pasta_da_musica,
    extrair_titulo_e_artista,
    formatar_tempo,
    normalizar_chave_de_palavra,
    normalizar_para_comparar,
    pastas_pendentes,
    salvar_json,
    salvar_metadados_no_arquivo,
    salvar_vocabulario_no_arquivo,
    vocabulario_conhecido,
)

PALETA = {
    "claro": {
        # tons escuros o bastante pra ler sobre branco e rosa-claro (os mesmos do site)
        "destaque": "#b82a73",
        "acerto": "#1f7048",
        "erro": "#b3274f",
        "texto_secundario": "#6f5f6d",
        "texto_principal": "#4a3b47",
        "fundo": "#f8f4fb",
        "fundo_lateral": "#ffffff",
        "cartao": "#ffffff",
        "cartao_claro": "#ffe1ee",
        "palavra_clicavel": "#fbf3fa",
        "sombra": "#e8d9ea",
    },
    "escuro": {
        "destaque": "#ff8fc4",
        "acerto": "#5fd39c",
        "erro": "#ff7fa3",
        "texto_secundario": "#c2aec0",
        "texto_principal": "#f5eaf3",
        "fundo": "#1c1420",
        "fundo_lateral": "#150e18",
        "cartao": "#2b2030",
        "cartao_claro": "#40293c",
        "palavra_clicavel": "#332638",
        "sombra": "#000000",
    },
}

FONTE_TITULO = "Baloo 2"
FONTE_CORPO = "Nunito"

MODO_OUVIR = "ouvir"
MODO_ESTUDAR = "estudar"
MODO_DITADO = "ditado"
MODO_TRADUZIR = "traduzir"
MODO_REVISAR = "revisar"
MODO_DEFI = "defi"

CAMINHO_PROGRESSO = Path(__file__).with_name("progresso_palavras.json")


def trocar_cores(valor, mapa: dict[str, str]):
    """Percorre a árvore de controles trocando as cores de um tema pelas do outro."""
    if isinstance(valor, str):
        return mapa.get(valor, valor)
    if isinstance(valor, list):
        novos = [trocar_cores(item, mapa) for item in valor]
        return novos if any(novo is not item for novo, item in zip(novos, valor)) else valor
    if not dataclasses.is_dataclass(valor) or isinstance(valor, type) or hasattr(valor, "_frozen"):
        return valor

    mudancas = {}
    for campo in dataclasses.fields(valor):
        if campo.name.startswith("_") or campo.name == "data":
            continue
        atual = getattr(valor, campo.name)
        novo = trocar_cores(atual, mapa)
        if novo is not atual:
            mudancas[campo.name] = novo
    if not isinstance(valor, ft.BaseControl):  # borda, sombra...: o Flet só percebe a mudança num objeto novo
        return dataclasses.replace(valor, **mudancas) if mudancas else valor
    for nome, novo in mudancas.items():
        setattr(valor, nome, novo)
    return valor


async def main(pagina: ft.Page):
    lista_de_musicas = carregar_lista_de_musicas()
    progresso = ProgressoEstudo(CAMINHO_PROGRESSO)
    estado = {
        "musica_selecionada": None,
        "indice_linha_atual": -1,
        "versao_letra": 0,
        "linha_selecionada": None,
        "seguir_letra_automaticamente": True,
        "tocando": False,
        "reproducao_iniciada": False,
        "offset_pygame": 0.0,
        "duracao_audio": 0.0,
        "audio_carregado": False,
        "modo": MODO_DEFI,
        "idioma_de_estudo": "pt",
        "acertos": 0,
        "tentativas": 0,
        "indice_ditado": None,
        "fim_trecho_ditado": None,
        "questoes_ditado": 0,
        "exercicio_traducao": None,
        "escuro": True,
        "filtro_busca": "",
        "aleatorio": False,
        "filtro_palavras": "",
        "ordenar_alfabeticamente": False,
    }

    def cor(chave: str) -> str:
        return PALETA["escuro" if estado["escuro"] else "claro"][chave]

    pagina.title = "aprenda francês cantando"
    pagina.fonts = {
        # o Flet precisa do arquivo .ttf, não do CSS do Google Fonts
        FONTE_TITULO: "https://fonts.gstatic.com/s/baloo2/v23/wXK0E3kTposypRydzVT08TS3JnAmtdjEyqpv.ttf",
        FONTE_CORPO: "https://fonts.gstatic.com/s/nunito/v32/XRXI3I6Li01BKofiOc5wtlZ2di8HDLshRTM.ttf",
    }
    pagina.theme_mode = ft.ThemeMode.DARK if estado["escuro"] else ft.ThemeMode.LIGHT
    pagina.theme = ft.Theme(font_family=FONTE_CORPO, color_scheme_seed=cor("destaque"))
    pagina.bgcolor = cor("fundo")
    pagina.padding = 0
    pagina.window.width = 1100
    pagina.window.height = 780

    def criar_cartao(titulo: str, conteudo: ft.Control, expandir: bool = False, compacto: bool = False) -> ft.Container:
        texto_etiqueta = ft.Text(
            f"˚ {titulo}", size=13, font_family=FONTE_TITULO, color=cor("destaque"),
            weight=ft.FontWeight.W_600, no_wrap=True,
        )
        etiqueta = ft.Container(
            padding=ft.Padding.symmetric(horizontal=13, vertical=5),
            border_radius=30,
            bgcolor=cor("cartao_claro"),
            content=texto_etiqueta,
            visible=not compacto,
        )
        return ft.Container(
            expand=expandir,
            border_radius=26 if not compacto else 20,
            bgcolor=cor("cartao"),
            padding=16 if not compacto else ft.Padding.symmetric(horizontal=18, vertical=8),
            shadow=ft.BoxShadow(blur_radius=22, spread_radius=-4, offset=ft.Offset(0, 8), color=cor("sombra")),
            content=ft.Column(
                expand=expandir,
                spacing=0 if compacto else 10,
                controls=[
                    etiqueta,
                    ft.Container(expand=expandir, content=conteudo),
                ],
            ),
        )

    try:
        pygame.mixer.init()
        aviso_sem_som = ""
    except pygame.error as erro:
        print(f"sem saída de som: {erro}", flush=True)
        os.environ["SDL_AUDIODRIVER"] = "dummy"  # toca em silêncio, mas o app abre e a letra anda
        pygame.mixer.init()
        aviso_sem_som = "nenhuma saída de som encontrada — conecte uma e reabra o app."
    pagina.on_disconnect = lambda e: pygame.mixer.music.stop()

    titulo_musica_texto = ft.Text("selecione uma música", size=32, font_family=FONTE_CORPO, color=cor("texto_principal"))
    artista_musica_texto = ft.Text("", size=16, color=cor("texto_secundario"))
    aviso_audio_texto = ft.Text(aviso_sem_som, size=13, color=cor("erro"), visible=bool(aviso_sem_som))

    capa_musica_cabecalho = ft.Container(
        width=80, height=80, bgcolor=cor("cartao_claro"), border_radius=22, alignment=ft.Alignment.CENTER,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        shadow=ft.BoxShadow(blur_radius=14, spread_radius=-4, offset=ft.Offset(0, 5), color=cor("sombra")),
        content=ft.Icon(ft.Icons.MUSIC_NOTE_ROUNDED, color=cor("destaque"), size=32),
    )

    titulo_mini_texto = ft.Text(
        "selecione uma música", size=12, font_family=FONTE_CORPO, max_lines=2,
    )
    artista_mini_texto = ft.Text(
        "", size=10, color=cor("texto_secundario"),
        no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS,
    )
    capa_mini = ft.Container(
        width=48, height=48, bgcolor=cor("cartao_claro"), border_radius=14, alignment=ft.Alignment.CENTER,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Icon(ft.Icons.MUSIC_NOTE_ROUNDED, color=cor("destaque"), size=22),
    )

    def ao_clicar_favoritar_player(e):
        if estado["musica_selecionada"]:
            ao_favoritar(estado["musica_selecionada"])

    def ao_clicar_excluir_player(e):
        if estado["musica_selecionada"]:
            pagina.run_task(confirmar_exclusao_musica, estado["musica_selecionada"])

    botao_favoritar_player = ft.IconButton(
        icon=ft.Icons.FAVORITE_BORDER_ROUNDED, icon_color=cor("texto_secundario"), icon_size=16,
        tooltip="favoritar", on_click=ao_clicar_favoritar_player,
    )
    botao_excluir_player = ft.IconButton(
        icon=ft.Icons.CLOSE_ROUNDED, icon_color=cor("texto_secundario"), icon_size=16,
        tooltip="remover música", on_click=ao_clicar_excluir_player,
    )

    coluna_letra = ft.ListView(expand=True, spacing=4, auto_scroll=False, padding=10)
    coluna_letra_ouvir = ft.ListView(
        expand=True,
        spacing=6,
        auto_scroll=False,
        scroll=ft.ScrollMode.ALWAYS,
        padding=10,
        visible=False,
    )
    coluna_palavras_aprendidas = ft.ListView(expand=True, spacing=4, auto_scroll=False, padding=10)

    painel_traducao = ft.Container(
        content=ft.Text(
            "clique em uma linha da letra para ver a tradução aqui.",
            color=cor("texto_secundario"),
            italic=True,
            size=18,
            font_family=FONTE_CORPO,
        ),
    )

    texto_placar = ft.Text("acertos: 0 / 0", size=15, font_family=FONTE_CORPO, color=cor("texto_secundario"))

    texto_ditado_etapa = ft.Text("trecho 1", size=13, color=cor("texto_secundario"))
    texto_ditado_instrucao = ft.Text(
        "ouça o trecho e escreva exatamente o que entendeu em francês",
        size=18,
        font_family=FONTE_CORPO,
        text_align=ft.TextAlign.CENTER,
    )
    campo_ditado = ft.TextField(
        label="o que você ouviu?",
        hint_text="escreva em francês",
        multiline=True,
        shift_enter=True,
        min_lines=2,
        max_lines=4,
        autofocus=True,
        border_radius=12,
    )
    texto_feedback_ditado = ft.Text("", size=16, font_family=FONTE_CORPO, selectable=True)
    texto_resposta_ditado = ft.Text("", size=17, font_family=FONTE_CORPO, selectable=True)
    progresso_ditado = ft.ProgressBar(value=0, color=cor("destaque"), bgcolor=cor("cartao_claro"))
    botao_ouvir_ditado = ft.Button("ouvir trecho", icon=ft.Icons.PLAY_ARROW_ROUNDED)
    botao_repetir_ditado = ft.IconButton(icon=ft.Icons.REPLAY_ROUNDED, tooltip="ouvir novamente")
    botao_revelar_ditado = ft.TextButton("não sei", icon=ft.Icons.VISIBILITY_ROUNDED)
    botao_pular_ditado = ft.TextButton("pular", icon=ft.Icons.SKIP_NEXT_ROUNDED)
    botao_conferir_ditado = ft.Button("conferir", icon=ft.Icons.CHECK_ROUNDED, bgcolor=cor("destaque"), color="white")
    botao_proximo_ditado = ft.Button("próximo", icon=ft.Icons.SKIP_NEXT_ROUNDED, visible=False)
    painel_ditado = criar_cartao(
        "ditado de escuta",
        ft.Column(
            expand=True,
            alignment=ft.MainAxisAlignment.CENTER,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=16,
            controls=[
                ft.Row([texto_ditado_etapa, ft.Container(expand=True), botao_repetir_ditado]),
                progresso_ditado,
                ft.Container(height=8),
                texto_ditado_instrucao,
                botao_ouvir_ditado,
                campo_ditado,
                texto_feedback_ditado,
                texto_resposta_ditado,
                ft.Row(
                    [botao_revelar_ditado, botao_pular_ditado, ft.Container(expand=True), botao_conferir_ditado, botao_proximo_ditado],
                    alignment=ft.MainAxisAlignment.END,
                ),
            ],
        ),
        expandir=True,
    )
    painel_ditado.visible = False

    texto_frase_ingles = ft.Text(
        "",
        size=24,
        weight=ft.FontWeight.W_600,
        font_family=FONTE_CORPO,
        text_align=ft.TextAlign.CENTER,
        selectable=True,
    )
    texto_origem_traducao = ft.Text("", size=12, color=cor("texto_secundario"), italic=True)
    campo_traducao_frances = ft.TextField(
        label="tradução em francês",
        hint_text="écrivez en français",
        multiline=True,
        shift_enter=True,
        min_lines=2,
        max_lines=4,
        autofocus=True,
        border_radius=12,
    )
    texto_feedback_traducao = ft.Text("", size=16, font_family=FONTE_CORPO, selectable=True)
    texto_gabarito_traducao = ft.Text("", size=17, font_family=FONTE_CORPO, selectable=True)
    botao_revelar_traducao = ft.TextButton("mostrar resposta", icon=ft.Icons.VISIBILITY_ROUNDED)
    botao_tentar_novamente_traducao = ft.TextButton(
        "ocultar e tentar de novo", icon=ft.Icons.VISIBILITY_OFF_ROUNDED, visible=False
    )
    botao_pular_traducao = ft.TextButton("pular", icon=ft.Icons.SKIP_NEXT_ROUNDED)
    botao_conferir_traducao = ft.Button("conferir", icon=ft.Icons.CHECK_ROUNDED, bgcolor=cor("destaque"), color="white")
    botao_proxima_traducao = ft.Button("próxima", icon=ft.Icons.SKIP_NEXT_ROUNDED, visible=False)
    painel_traduzir = criar_cartao(
        "inglês → francês",
        ft.Column(
            expand=True,
            alignment=ft.MainAxisAlignment.CENTER,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=16,
            controls=[
                ft.Row([ft.Container(expand=True), texto_origem_traducao]),
                ft.Text("traduza para francês", size=15, color=cor("texto_secundario")),
                texto_frase_ingles,
                campo_traducao_frances,
                texto_feedback_traducao,
                texto_gabarito_traducao,
                ft.Row(
                    [botao_revelar_traducao, botao_tentar_novamente_traducao, botao_pular_traducao, ft.Container(expand=True), botao_conferir_traducao, botao_proxima_traducao],
                    alignment=ft.MainAxisAlignment.END,
                ),
            ],
        ),
        expandir=True,
    )
    painel_traduzir.visible = False

    slider_progresso = ft.Slider(min=0, max=100, value=0, active_color=cor("destaque"), expand=True)
    texto_tempo_atual = ft.Text("00:00", size=11, color=cor("texto_secundario"))
    texto_tempo_total = ft.Text("00:00", size=11, color=cor("texto_secundario"))

    botao_anterior = ft.IconButton(icon=ft.Icons.SKIP_PREVIOUS_ROUNDED, icon_size=18, icon_color=cor("texto_secundario"))
    botao_play_pause = ft.IconButton(
        icon=ft.Icons.PLAY_ARROW_ROUNDED, icon_size=26, icon_color=cor("destaque"),
    )
    botao_proximo = ft.IconButton(icon=ft.Icons.SKIP_NEXT_ROUNDED, icon_size=18, icon_color=cor("texto_secundario"))
    botao_aleatorio = ft.IconButton(
        icon=ft.Icons.SHUFFLE_ROUNDED,
        icon_size=15,
        icon_color=cor("texto_secundario"),
        tooltip="ativar modo aleatório e trocar de música",
    )

    def ao_mudar_volume(e):
        pygame.mixer.music.set_volume(float(e.control.value) / 100)

    slider_volume = ft.Slider(
        min=0, max=100, value=70, width=150, active_color=cor("destaque"), on_change=ao_mudar_volume,
    )
    pygame.mixer.music.set_volume(0.7)

    switch_seguir_letra = ft.Switch(
        label="traduzir linha atual automaticamente", value=True, active_color=cor("destaque"),
    )

    painel_defi = PainelDefi(pagina, cor, ao_fechar=lambda: mudar_modo(MODO_OUVIR))

    def criar_botao_de_modo(rotulo: str, valor_do_modo: str):
        eh_ativo = estado["modo"] == valor_do_modo
        return ft.Container(
            content=ft.Text(rotulo, size=14, font_family=FONTE_CORPO, weight=ft.FontWeight.W_600, color="white" if eh_ativo else cor("texto_principal")),
            bgcolor=cor("destaque") if eh_ativo else cor("cartao"),
            border_radius=30,
            padding=ft.Padding.symmetric(horizontal=16, vertical=8),
            shadow=ft.BoxShadow(blur_radius=12, spread_radius=-6, offset=ft.Offset(0, 4), color=cor("sombra")) if eh_ativo else None,
            on_click=lambda e, m=valor_do_modo: mudar_modo(m),
            ink=True,
        )

    linha_seletor_de_modo = ft.Row(spacing=8, wrap=True)

    def criar_botao_de_idioma(rotulo: str, valor_do_idioma: str):
        eh_ativo = estado["idioma_de_estudo"] == valor_do_idioma
        return ft.Container(
            content=ft.Text(rotulo, size=16, font_family=FONTE_CORPO, weight=ft.FontWeight.W_600 if eh_ativo else None, color=cor("destaque") if eh_ativo else cor("texto_secundario")),
            bgcolor=cor("cartao_claro") if eh_ativo else "transparent",
            border_radius=20,
            padding=ft.Padding.symmetric(horizontal=13, vertical=6),
            on_click=lambda e, i=valor_do_idioma: mudar_idioma_de_estudo(i),
            ink=True,
        )

    linha_seletor_de_idioma = ft.Row(spacing=6)

    def redesenhar_seletores():
        linha_seletor_de_modo.controls = [
            criar_botao_de_modo("ouvir", MODO_OUVIR),
            criar_botao_de_modo("modo estudo", MODO_ESTUDAR),
            criar_botao_de_modo("ditado", MODO_DITADO),
            criar_botao_de_modo("inglês → francês", MODO_TRADUZIR),
            criar_botao_de_modo("palavras aprendidas", MODO_REVISAR),
        ]
        linha_seletor_de_idioma.controls = [
            ft.Text("praticar em:", size=15, font_family=FONTE_CORPO, color=cor("texto_secundario")),
            criar_botao_de_idioma("português", "pt"),
            criar_botao_de_idioma("english", "en"),
        ]
        linha_seletor_de_idioma.visible = estado["modo"] in (MODO_ESTUDAR, MODO_REVISAR)
        switch_seguir_letra.visible = estado["modo"] == MODO_OUVIR
        painel_traducao.visible = estado["modo"] == MODO_OUVIR
        texto_placar.visible = estado["modo"] == MODO_ESTUDAR
        if estado["modo"] == MODO_ESTUDAR:
            texto_placar.value = f"acertos: {estado['acertos']} / {estado['tentativas']}"
        janela_letra.visible = estado["modo"] in (MODO_OUVIR, MODO_ESTUDAR)
        painel_ditado.visible = estado["modo"] == MODO_DITADO
        painel_traduzir.visible = estado["modo"] == MODO_TRADUZIR
        janela_palavras_aprendidas.visible = estado["modo"] == MODO_REVISAR
        coluna_letra.visible = estado["modo"] == MODO_ESTUDAR
        coluna_letra_ouvir.visible = estado["modo"] == MODO_OUVIR
        modo_defi = estado["modo"] == MODO_DEFI
        linha_seletor_de_modo.visible = not modo_defi
        if modo_defi:
            painel_defi.mostrar()
        else:
            painel_defi.ocultar()
        cabecalho_musica.visible = not modo_defi
        linha_auxiliar_estudo.visible = not modo_defi
        barra_agora_tocando.visible = not modo_defi
        linha_switch_seguir.visible = estado["modo"] == MODO_OUVIR
        cartao_traducao.visible = estado["modo"] == MODO_OUVIR

    def mudar_modo(novo_modo: str):
        if novo_modo == MODO_DEFI and estado["tocando"]:
            pygame.mixer.music.pause()
            estado["tocando"] = False
            botao_play_pause.icon = ft.Icons.PLAY_ARROW_ROUNDED
        if estado["fim_trecho_ditado"] is not None and novo_modo != MODO_DITADO:
            pygame.mixer.music.pause()
            estado["fim_trecho_ditado"] = None
            estado["tocando"] = False
            botao_play_pause.icon = ft.Icons.PLAY_ARROW_ROUNDED
        estado["modo"] = novo_modo
        redesenhar_seletores()
        atualizar_letra_na_tela()
        atualizar_lista_de_palavras_aprendidas()
        if novo_modo == MODO_DITADO:
            preparar_ditado()
        elif novo_modo == MODO_TRADUZIR:
            preparar_traducao()
        pagina.update()

    def mudar_idioma_de_estudo(novo_idioma: str):
        estado["idioma_de_estudo"] = novo_idioma
        redesenhar_seletores()
        atualizar_letra_na_tela()
        atualizar_lista_de_palavras_aprendidas()
        pagina.update()

    def mostrar_traducao_da_linha(indice: int, atualizar_pagina: bool = True):
        if estado["musica_selecionada"] is None:
            return

        linhas = estado["musica_selecionada"]["linhas"]
        if indice < 0 or indice >= len(linhas):
            return

        linha = linhas[indice]
        estado["linha_selecionada"] = indice

        painel_traducao.content = ft.Column(
            spacing=8,
            controls=[
                ft.Text(linha["fr"], size=16, italic=True, font_family=FONTE_CORPO, color=cor("texto_secundario")),
                ft.Divider(height=1, color=cor("cartao_claro")),
                ft.Row([ft.Text("pt", size=13, font_family=FONTE_CORPO, color=cor("destaque"), weight=ft.FontWeight.BOLD), ft.Text(linha.get("pt", ""), size=18, font_family=FONTE_CORPO, weight=ft.FontWeight.W_600, expand=True)]),
                ft.Row([ft.Text("en", size=13, font_family=FONTE_CORPO, color=cor("destaque"), weight=ft.FontWeight.BOLD), ft.Text(linha.get("en", ""), size=18, font_family=FONTE_CORPO, color=cor("texto_principal"), expand=True)]),
            ],
        )
        atualizar_destaques_letra_ouvir()
        if atualizar_pagina:
            pagina.update()

    campo_resposta = ft.TextField(label="sua tradução", autofocus=True)
    texto_feedback_dialogo = ft.Text("", size=14)
    texto_palavra_dialogo = ft.Text("", size=32, font_family=FONTE_CORPO, color=cor("destaque"))

    estado_dialogo = {"chave_palavra": None, "palavra_original": None, "musica": None, "pontuada": False}

    def abrir_dialogo_da_palavra(palavra_bruta: str, musica: dict | None = None):
        chave = normalizar_chave_de_palavra(palavra_bruta)
        if not chave:
            return

        estado_dialogo["chave_palavra"] = chave
        estado_dialogo["palavra_original"] = palavra_bruta
        estado_dialogo["musica"] = musica or estado["musica_selecionada"]
        estado_dialogo["pontuada"] = False

        texto_palavra_dialogo.value = palavra_bruta
        campo_resposta.value = ""
        campo_resposta.border_color = None
        texto_feedback_dialogo.value = ""
        texto_feedback_dialogo.color = cor("texto_secundario")

        pagina.show_dialog(dialogo_palavra)
        pagina.update()

    def dialogo_mudou(musica: dict, chave: str) -> bool:
        return estado_dialogo["musica"] is not musica or estado_dialogo["chave_palavra"] != chave

    def pontuar(acertou: bool, traducao: str):
        # só a primeira tentativa conta: depois dela a resposta já apareceu na tela
        if estado_dialogo["pontuada"]:
            return
        estado_dialogo["pontuada"] = True
        estado["tentativas"] += 1
        estado["acertos"] += acertou
        texto_placar.value = f"acertos: {estado['acertos']} / {estado['tentativas']}"
        progresso.registrar_palavra(
            estado_dialogo["chave_palavra"], estado["idioma_de_estudo"], traducao,
            estado_dialogo["musica"]["titulo"], acertou,
        )
        atualizar_lista_de_palavras_aprendidas()

    async def conferir_resposta(e):
        if not campo_resposta.value.strip():
            texto_feedback_dialogo.value = "escreva uma tradução primeiro."
            texto_feedback_dialogo.color = cor("erro")
            pagina.update()
            return

        # a música do diálogo, não a selecionada: o player pode avançar durante a tradução
        musica = estado_dialogo["musica"]
        vocabulario = musica["vocabulario"]
        chave = estado_dialogo["chave_palavra"]
        entrada = vocabulario.get(chave)

        idioma = estado["idioma_de_estudo"]

        if entrada is None or not entrada.get(idioma):
            resposta_do_usuario = campo_resposta.value.strip()
            texto_feedback_dialogo.value = "conferindo..."
            texto_feedback_dialogo.color = cor("texto_secundario")
            pagina.update()

            traducao_referencia = await asyncio.to_thread(tentar_traduzir, chave, idioma)
            if not traducao_referencia:
                # sem referência não dá pra saber se está certo: gravar o palpite estragaria o gabarito
                if not dialogo_mudou(musica, chave):
                    texto_feedback_dialogo.value = "não consegui conferir agora (tradutor fora do ar). nada foi salvo."
                    texto_feedback_dialogo.color = cor("erro")
                pagina.update()
                return

            corrigir = normalizar_para_comparar(traducao_referencia) != normalizar_para_comparar(resposta_do_usuario)
            vocabulario[chave] = vocabulario.get(chave, {"pt": "", "en": ""})
            vocabulario[chave][idioma] = traducao_referencia if corrigir else resposta_do_usuario
            if Path(musica["caminho_do_json"]).exists():
                salvar_vocabulario_no_arquivo(musica["caminho_do_json"], vocabulario)
            atualizar_letra_na_tela()
            if dialogo_mudou(musica, chave):
                pagina.update()
                return
            pontuar(not corrigir, traducao_referencia)

            if corrigir:
                texto_feedback_dialogo.value = f"você disse '{resposta_do_usuario}' — a tradução mais comum é '{traducao_referencia}', salvei essa"
                texto_feedback_dialogo.color = cor("erro")
                campo_resposta.value = traducao_referencia
                campo_resposta.border_color = cor("erro")
            else:
                texto_feedback_dialogo.value = "palavra cadastrada no vocabulário!"
                texto_feedback_dialogo.color = cor("destaque")
                campo_resposta.border_color = cor("acerto")
        else:
            avaliacao = avaliar_resposta(campo_resposta.value, entrada[idioma])
            pontuar(avaliacao["status"] == "certo", entrada[idioma])

            if avaliacao["status"] == "certo":
                texto_feedback_dialogo.value = "isso aí!"
                texto_feedback_dialogo.color = cor("acerto")
                campo_resposta.border_color = cor("acerto")
            elif avaliacao["status"] == "quase":
                texto_feedback_dialogo.value = f"quase — resposta: {entrada[idioma]}"
                texto_feedback_dialogo.color = cor("erro")
                campo_resposta.value = entrada[idioma]
                campo_resposta.border_color = cor("erro")
            else:
                texto_feedback_dialogo.value = f"era: {entrada[idioma]}"
                texto_feedback_dialogo.color = cor("erro")
                campo_resposta.value = entrada[idioma]
                campo_resposta.border_color = cor("erro")

        pagina.update()

    async def revelar_resposta(e):
        musica = estado_dialogo["musica"]
        vocabulario = musica["vocabulario"]
        chave = estado_dialogo["chave_palavra"]
        entrada = vocabulario.get(chave)
        idioma = estado["idioma_de_estudo"]

        traducao = entrada.get(idioma) if entrada else None

        if not traducao:
            texto_feedback_dialogo.value = "buscando..."
            texto_feedback_dialogo.color = cor("texto_secundario")
            pagina.update()

            traducao = await asyncio.to_thread(tentar_traduzir, chave, idioma)
            if traducao:
                vocabulario[chave] = vocabulario.get(chave, {"pt": "", "en": ""})
                vocabulario[chave][idioma] = traducao
                if Path(musica["caminho_do_json"]).exists():
                    salvar_vocabulario_no_arquivo(musica["caminho_do_json"], vocabulario)
                atualizar_letra_na_tela()
            if dialogo_mudou(musica, chave):
                pagina.update()
                return

        if not traducao:
            texto_feedback_dialogo.value = "não consegui encontrar a tradução dessa palavra."
            texto_feedback_dialogo.color = cor("erro")
            pagina.update()
            return

        pontuar(False, traducao)
        texto_feedback_dialogo.value = f"era: {traducao}"
        texto_feedback_dialogo.color = cor("erro")
        campo_resposta.value = traducao
        campo_resposta.border_color = cor("erro")
        pagina.update()

    def fechar_dialogo(e=None):
        pagina.pop_dialog()
        pagina.update()

    campo_resposta.on_submit = conferir_resposta

    botao_fechar_dialogo_palavra = ft.IconButton(
        icon=ft.Icons.CLOSE_ROUNDED, icon_size=18, icon_color=cor("texto_secundario"), on_click=fechar_dialogo,
    )

    dialogo_palavra = ft.AlertDialog(
        modal=True,
        title=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[texto_palavra_dialogo, botao_fechar_dialogo_palavra],
        ),
        content=ft.Column(
            tight=True,
            spacing=10,
            controls=[
                ft.Text("qual é a tradução dessa palavra?", size=15, font_family=FONTE_CORPO, color=cor("texto_secundario")),
                campo_resposta,
                texto_feedback_dialogo,
            ],
        ),
        actions=[
            ft.TextButton("não sei", on_click=revelar_resposta, style=ft.ButtonStyle(color=cor("erro"))),
            ft.Button("conferir", on_click=conferir_resposta, bgcolor=cor("destaque"), color="white"),
        ],
    )

    def chave_da_linha(indice: int) -> str:
        # muda a cada remontagem: o Flet congela um controle novo que repete a "key" de um antigo
        return f"{estado['versao_letra']}-{indice}"

    def montar_linha_modo_ouvir(indice: int, linha: dict):
        eh_linha_atual = indice == estado["indice_linha_atual"]
        eh_linha_selecionada = indice == estado["linha_selecionada"]

        return ft.Container(
            key=ft.ScrollKey(chave_da_linha(indice)),
            content=ft.Text(
                linha["fr"],
                size=21 if eh_linha_atual else 18,
                weight=ft.FontWeight.BOLD if eh_linha_atual else ft.FontWeight.NORMAL,
                color=cor("destaque") if eh_linha_atual else cor("texto_principal"),
            ),
            padding=ft.Padding.symmetric(vertical=8, horizontal=14),
            bgcolor=cor("cartao_claro") if eh_linha_selecionada else None,
            on_click=lambda e, indice=indice, linha=linha: pagina.run_task(ao_clicar_linha, indice, linha),
            ink=True,
            animate=200,
        )

    def atualizar_destaques_letra_ouvir():
        for indice, controle in enumerate(coluna_letra_ouvir.controls):
            eh_linha_atual = indice == estado["indice_linha_atual"]
            eh_linha_selecionada = indice == estado["linha_selecionada"]
            controle.content.size = 21 if eh_linha_atual else 18
            controle.content.weight = ft.FontWeight.BOLD if eh_linha_atual else ft.FontWeight.NORMAL
            controle.content.color = cor("destaque") if eh_linha_atual else cor("texto_principal")
            controle.bgcolor = cor("cartao_claro") if eh_linha_atual or eh_linha_selecionada else None

    def atualizar_destaque_letra_estudar():
        for indice, controle in enumerate(coluna_letra.controls):
            controle.bgcolor = cor("cartao_claro") if indice == estado["indice_linha_atual"] else None

    def montar_linha_modo_estudar(indice: int, linha: dict):
        eh_linha_atual = indice == estado["indice_linha_atual"]
        palavras = dividir_linha_em_palavras(linha["fr"])
        vocabulario = estado["musica_selecionada"]["vocabulario"]

        chips_das_palavras = []
        for palavra in palavras:
            chave = normalizar_chave_de_palavra(palavra)

            if chave.isdigit():
                chips_das_palavras.append(
                    ft.Container(
                        content=ft.Text(palavra, size=18, font_family=FONTE_CORPO, color=cor("texto_secundario")),
                        padding=ft.Padding.symmetric(vertical=4, horizontal=8),
                    )
                )
                continue

            entrada = vocabulario.get(chave)
            eh_traduzida = bool(entrada and entrada.get(estado["idioma_de_estudo"]))

            chips_das_palavras.append(
                ft.Container(
                    content=ft.Text(
                        palavra,
                        size=18,
                        font_family=FONTE_CORPO,
                        color="white" if eh_traduzida else cor("texto_principal"),
                        weight=ft.FontWeight.W_600 if eh_traduzida else None,
                    ),
                    padding=ft.Padding.symmetric(vertical=4, horizontal=8),
                    border_radius=8,
                    bgcolor=cor("destaque") if eh_traduzida else cor("palavra_clicavel"),
                    on_click=lambda e, p=palavra: abrir_dialogo_da_palavra(p),
                    ink=True,
                )
            )

        return ft.Container(
            content=ft.Row(controls=chips_das_palavras, wrap=True, spacing=6, run_spacing=6),
            padding=ft.Padding.symmetric(vertical=6, horizontal=10),
            border_radius=10,
            bgcolor=cor("cartao_claro") if eh_linha_atual else None,
            animate=200,
        )

    def atualizar_letra_na_tela():
        if estado["musica_selecionada"] is None:
            return

        linhas = estado["musica_selecionada"]["linhas"]

        if estado["modo"] == MODO_OUVIR:
            estado["versao_letra"] += 1
            coluna_letra_ouvir.controls.clear()
            for indice, linha in enumerate(linhas):
                coluna_letra_ouvir.controls.append(montar_linha_modo_ouvir(indice, linha))
        elif estado["modo"] == MODO_ESTUDAR:
            coluna_letra.controls.clear()
            for indice, linha in enumerate(linhas):
                coluna_letra.controls.append(montar_linha_modo_estudar(indice, linha))

    def praticar_palavra(item: dict):
        musica = next(
            (m for m in lista_de_musicas if m["vocabulario"].get(item["palavra"], {}).get(item["idioma"])), None
        )
        # música excluída: o próprio ponto fraco guarda a tradução, então ainda dá pra praticar
        abrir_dialogo_da_palavra(item["palavra"], musica or {
            "titulo": item["musica"],
            "vocabulario": {item["palavra"]: {item["idioma"]: item["traducao"]}},
        })

    def praticar_frase(frase: dict):
        mudar_modo(MODO_TRADUZIR)
        preparar_traducao(exercicio={"en": frase["en"] or frase["pt"], "fr": frase["fr"], "origem": "revisão"})

    def montar_item_de_revisao(principal: str, detalhe: str, origem: str, ao_clicar=None) -> ft.Container:
        return ft.Container(
            padding=ft.Padding.symmetric(vertical=8, horizontal=12),
            border=ft.Border.all(1, cor("cartao_claro")),
            bgcolor=cor("palavra_clicavel"),
            on_click=ao_clicar,
            ink=ao_clicar is not None,
            content=ft.Row(
                controls=[
                    ft.Text(principal, size=19, font_family=FONTE_CORPO, weight=ft.FontWeight.BOLD, color=cor("texto_principal"), expand=2),
                    ft.Text(detalhe, size=17, font_family=FONTE_CORPO, color=cor("destaque"), expand=2),
                    ft.Text(origem, size=13, font_family=FONTE_CORPO, color=cor("texto_secundario"), no_wrap=True),
                ],
            ),
        )

    def atualizar_lista_de_palavras_aprendidas():
        if estado["modo"] != MODO_REVISAR:
            return

        idioma = estado["idioma_de_estudo"]
        filtro = normalizar_para_comparar(estado["filtro_palavras"])

        def passa_no_filtro(*textos: str) -> bool:
            return not filtro or any(filtro in normalizar_para_comparar(texto) for texto in textos)

        def rotulo_de_erros(item: dict) -> str:
            return f"{item['erros']} erro{'s' if item['erros'] > 1 else ''} · praticar"

        # a resposta dos pontos fracos fica escondida: a ideia é tentar de novo
        fracos = [
            montar_item_de_revisao(p["palavra"], rotulo_de_erros(p), p["musica"], lambda e, p=p: praticar_palavra(p))
            for p in progresso.palavras_fracas(idioma) if passa_no_filtro(p["palavra"])
        ] + [
            montar_item_de_revisao(f["en"] or f["pt"], rotulo_de_erros(f), "frase", lambda e, f=f: praticar_frase(f))
            for f in progresso.frases_fracas() if (f["en"] or f["pt"]) and passa_no_filtro(f["en"], f["pt"])
        ]
        aprendidas = [
            montar_item_de_revisao(p["palavra"], p["traducao"], p["musica"])
            for p in progresso.aprendidas(idioma) if passa_no_filtro(p["palavra"], p["traducao"])
        ]

        controles = []
        for titulo, itens in (("pontos fracos", fracos), ("aprendidas", aprendidas)):
            if itens:
                controles.append(ft.Text(f"{titulo} ({len(itens)})", size=15, font_family=FONTE_TITULO, color=cor("destaque")))
                controles.extend(itens)
        if not controles:
            mensagem = (
                "nada encontrado." if filtro
                else "nada por aqui ainda — acerte palavras no modo estudo e elas aparecem nesta lista."
            )
            controles.append(ft.Text(mensagem, color=cor("texto_secundario"), font_family=FONTE_CORPO, size=17, italic=True))
        coluna_palavras_aprendidas.controls = controles

    def extrair_capa_do_mp3(caminho_absoluto: str) -> bytes | None:
        try:
            apics = ID3(caminho_absoluto).getall("APIC")
            return apics[0].data if apics else None
        except Exception:
            return None

    def icone_capa_padrao(tamanho: int) -> ft.Icon:
        return ft.Icon(ft.Icons.MUSIC_NOTE_ROUNDED, color=cor("destaque"), size=tamanho)

    async def selecionar_musica(musica: dict):
        if estado["modo"] == MODO_DEFI:
            estado["modo"] = MODO_OUVIR
            redesenhar_seletores()
        estado["musica_selecionada"] = musica
        estado["indice_linha_atual"] = -1
        estado["linha_selecionada"] = None
        estado["acertos"] = 0
        estado["tentativas"] = 0
        estado["indice_ditado"] = None
        estado["fim_trecho_ditado"] = None
        estado["questoes_ditado"] = 0
        estado["exercicio_traducao"] = None
        texto_placar.value = "acertos: 0 / 0"

        titulo_musica_texto.value = musica["titulo"]
        artista_musica_texto.value = musica["artista"]
        titulo_mini_texto.value = musica["titulo"]
        artista_mini_texto.value = musica["artista"]
        botao_favoritar_player.icon = ft.Icons.FAVORITE_ROUNDED if musica["favorito"] else ft.Icons.FAVORITE_BORDER_ROUNDED
        botao_favoritar_player.icon_color = cor("destaque") if musica["favorito"] else cor("texto_secundario")
        redesenhar_lista_de_musicas()

        pygame.mixer.music.stop()
        caminho_audio_absoluto = musica.get("caminho_audio_absoluto")

        capa = extrair_capa_do_mp3(caminho_audio_absoluto) if caminho_audio_absoluto else None
        if capa:
            capa_musica_cabecalho.content = ft.Image(src=capa, width=76, height=76, fit=ft.BoxFit.COVER)
            capa_mini.content = ft.Image(src=capa, width=44, height=44, fit=ft.BoxFit.COVER)
        else:
            capa_musica_cabecalho.content = icone_capa_padrao(32)
            capa_mini.content = icone_capa_padrao(22)

        estado["audio_carregado"] = False
        estado["duracao_audio"] = 0.0
        aviso = aviso_sem_som
        if caminho_audio_absoluto:
            try:
                pygame.mixer.music.load(caminho_audio_absoluto)
                estado["audio_carregado"] = True
                estado["duracao_audio"] = duracao_do_audio(caminho_audio_absoluto)
            except pygame.error as erro:
                print(f"não consegui abrir {caminho_audio_absoluto}: {erro}", flush=True)
                aviso = "não consegui abrir o áudio dessa música — o mp3 pode estar corrompido."
        aviso_audio_texto.value = aviso
        aviso_audio_texto.visible = bool(aviso)

        slider_progresso.max = estado["duracao_audio"] or 100
        texto_tempo_total.value = formatar_tempo(estado["duracao_audio"])
        texto_tempo_atual.value = "00:00"
        slider_progresso.value = 0

        estado["tocando"] = False
        estado["reproducao_iniciada"] = False
        estado["offset_pygame"] = 0.0
        botao_play_pause.icon = ft.Icons.PLAY_ARROW_ROUNDED

        painel_traducao.content = ft.Text(
            "clique em uma linha da letra para ver a tradução aqui.",
            color=cor("texto_secundario"),
            size=18,
            font_family=FONTE_CORPO,
            italic=True,
        )

        atualizar_letra_na_tela()
        if estado["modo"] == MODO_DITADO:
            preparar_ditado()
        elif estado["modo"] == MODO_TRADUZIR:
            preparar_traducao()
        pagina.update()

    def musica_vizinha(passo: int) -> dict:
        # a busca filtra só a tela: o player segue pela lista completa, na ordem em que ela aparece
        musicas = ordenar_musicas(lista_de_musicas)
        atual = estado["musica_selecionada"]["caminho_do_json"]
        indice = next((i for i, m in enumerate(musicas) if m["caminho_do_json"] == atual), -1)
        return musicas[(indice + passo) % len(musicas)]

    def escolher_proxima_musica():
        if not lista_de_musicas or estado["musica_selecionada"] is None:
            return None

        if estado["aleatorio"]:
            candidatas = [
                m for m in lista_de_musicas
                if m["caminho_do_json"] != estado["musica_selecionada"]["caminho_do_json"]
            ]
            return random.choice(candidatas) if candidatas else lista_de_musicas[0]

        return musica_vizinha(1)

    def escolher_musica_anterior():
        if not lista_de_musicas or estado["musica_selecionada"] is None:
            return None
        return musica_vizinha(-1)

    async def trocar_de_musica(musica: dict | None):
        if not musica:
            return
        estava_tocando = estado["tocando"]
        await selecionar_musica(musica)
        if estava_tocando and estado["modo"] != MODO_DITADO:  # o ditado já toca o próprio trecho
            await ao_clicar_play_pause(None)

    async def ao_clicar_proximo(e):
        await trocar_de_musica(escolher_proxima_musica())

    async def ao_clicar_anterior(e):
        await trocar_de_musica(escolher_musica_anterior())

    def ao_clicar_aleatorio(e):
        estado["aleatorio"] = not estado["aleatorio"]
        botao_aleatorio.icon_color = cor("destaque") if estado["aleatorio"] else cor("texto_secundario")
        botao_aleatorio.tooltip = "desativar modo aleatório" if estado["aleatorio"] else "ativar modo aleatório e trocar de música"
        pagina.update()
        if estado["aleatorio"]:
            pagina.run_task(ao_clicar_proximo, None)

    def tem_audio_carregado() -> bool:
        return bool(estado["musica_selecionada"] and estado["audio_carregado"])

    async def ao_clicar_play_pause(e):
        if not tem_audio_carregado():
            return

        if estado["tocando"]:
            pygame.mixer.music.pause()
            botao_play_pause.icon = ft.Icons.PLAY_ARROW_ROUNDED
        else:
            if estado["reproducao_iniciada"]:
                pygame.mixer.music.unpause()
            else:
                pygame.mixer.music.play(start=estado["offset_pygame"])
                estado["reproducao_iniciada"] = True
            botao_play_pause.icon = ft.Icons.PAUSE_ROUNDED
        estado["tocando"] = not estado["tocando"]
        pagina.update()

    async def atualizar_posicao(posicao_segundos: float):
        texto_tempo_atual.value = formatar_tempo(posicao_segundos)
        slider_progresso.value = min(posicao_segundos, slider_progresso.max)

        if estado["musica_selecionada"] is None:
            return

        linhas = estado["musica_selecionada"]["linhas"]
        novo_indice = encontrar_indice_da_linha_atual(linhas, posicao_segundos)

        if novo_indice != estado["indice_linha_atual"]:
            estado["indice_linha_atual"] = novo_indice

            if estado["modo"] == MODO_OUVIR:
                if switch_seguir_letra.value:
                    mostrar_traducao_da_linha(novo_indice, atualizar_pagina=False)
                atualizar_destaques_letra_ouvir()
            elif estado["modo"] == MODO_ESTUDAR:
                atualizar_destaque_letra_estudar()

            pagina.update()
            if estado["modo"] == MODO_OUVIR and novo_indice >= 0:
                await coluna_letra_ouvir.scroll_to(scroll_key=chave_da_linha(novo_indice), duration=300)

    async def buscar_posicao(segundos: float):
        if not tem_audio_carregado():
            return

        estado["offset_pygame"] = segundos
        pygame.mixer.music.play(start=segundos)
        estado["reproducao_iniciada"] = True
        estado["tocando"] = True
        botao_play_pause.icon = ft.Icons.PAUSE_ROUNDED
        await atualizar_posicao(segundos)
        pagina.update()

    async def ao_arrastar_slider(e):
        await buscar_posicao(float(e.control.value))

    async def ao_clicar_linha(indice: int, linha: dict):
        await buscar_posicao(linha["tempo"])
        mostrar_traducao_da_linha(indice)

    def obter_linha_ditado():
        musica = estado["musica_selecionada"]
        indice = estado["indice_ditado"]
        if not musica or indice is None or indice >= len(musica["linhas"]):
            return None
        return musica["linhas"][indice]

    async def tocar_trecho_ditado(e=None):
        linha = obter_linha_ditado()
        musica = estado["musica_selecionada"]
        if not linha or not musica or not tem_audio_carregado():
            texto_feedback_ditado.value = "essa música está sem áudio para praticar."
            pagina.update()
            return

        estado["fim_trecho_ditado"] = fim_do_trecho(
            musica["linhas"], estado["indice_ditado"], estado["duracao_audio"]
        )
        await buscar_posicao(float(linha["tempo"]))

    def preparar_ditado(e=None):
        musica = estado["musica_selecionada"]
        if not musica:
            texto_ditado_instrucao.value = "escolha uma música para começar."
            return

        validos = indices_validos_para_ditado(musica["linhas"], estado["duracao_audio"])
        if not validos:
            texto_ditado_instrucao.value = "essa música não tem trechos adequados para ditado."
            campo_ditado.disabled = True
            return

        anterior = estado["indice_ditado"]
        opcoes = [indice for indice in validos if indice != anterior] or validos
        estado["indice_ditado"] = random.choice(opcoes)
        estado["fim_trecho_ditado"] = None
        estado["questoes_ditado"] += 1
        texto_ditado_etapa.value = f"trecho {estado['questoes_ditado']}"
        progresso_ditado.value = min((estado["questoes_ditado"] - 1) % 10 / 10, 1)
        texto_ditado_instrucao.value = "ouça o trecho e escreva exatamente o que entendeu em francês"
        campo_ditado.value = ""
        campo_ditado.disabled = False
        texto_feedback_ditado.value = ""
        texto_resposta_ditado.value = ""
        botao_conferir_ditado.visible = True
        botao_revelar_ditado.visible = True
        botao_pular_ditado.visible = True
        botao_proximo_ditado.visible = False
        pagina.update()
        pagina.run_task(tocar_trecho_ditado)

    def finalizar_pergunta_ditado():
        campo_ditado.disabled = True
        botao_conferir_ditado.visible = False
        botao_revelar_ditado.visible = False
        botao_pular_ditado.visible = False
        botao_proximo_ditado.visible = True

    def conferir_ditado(e=None):
        linha = obter_linha_ditado()
        if not linha:
            return
        resultado = avaliar_resposta(campo_ditado.value, linha["fr"])
        if resultado["status"] == "vazio":
            texto_feedback_ditado.value = "digite o que você ouviu primeiro."
            texto_feedback_ditado.color = cor("erro")
            pagina.update()
            return

        if resultado["status"] == "certo":
            texto_feedback_ditado.value = "certo! você ouviu muito bem. 🌸"
            texto_feedback_ditado.color = cor("acerto")
        elif resultado["status"] == "quase":
            texto_feedback_ditado.value = "quase! " + explicar_diferenca(resultado)
            texto_feedback_ditado.color = cor("erro")
        else:
            texto_feedback_ditado.value = "ainda não. compare sua resposta com a letra."
            texto_feedback_ditado.color = cor("erro")

        progresso.registrar_frase(linha, resultado["status"] == "certo")
        traducao = linha.get(estado["idioma_de_estudo"], "")
        texto_resposta_ditado.value = f"resposta: {linha['fr']}\ntradução: {traducao}"
        finalizar_pergunta_ditado()
        pagina.update()

    def revelar_ditado(e=None):
        linha = obter_linha_ditado()
        if not linha:
            return
        texto_feedback_ditado.value = "sem problema — ouça de novo acompanhando a resposta."
        texto_feedback_ditado.color = cor("texto_secundario")
        traducao = linha.get(estado["idioma_de_estudo"], "")
        texto_resposta_ditado.value = f"resposta: {linha['fr']}\ntradução: {traducao}"
        finalizar_pergunta_ditado()
        pagina.update()
        pagina.run_task(tocar_trecho_ditado)

    campo_ditado.on_submit = conferir_ditado
    botao_ouvir_ditado.on_click = tocar_trecho_ditado
    botao_repetir_ditado.on_click = tocar_trecho_ditado
    botao_conferir_ditado.on_click = conferir_ditado
    botao_revelar_ditado.on_click = revelar_ditado
    botao_pular_ditado.on_click = preparar_ditado
    botao_proximo_ditado.on_click = preparar_ditado

    def preparar_traducao(e=None, exercicio: dict | None = None):
        musica = estado["musica_selecionada"]
        linhas = musica["linhas"] if musica else []
        exercicios = exercicios_ingles_para_frances(linhas)
        anterior = estado["exercicio_traducao"]
        opcoes = [item for item in exercicios if item != anterior] or exercicios
        if not opcoes:
            texto_frase_ingles.value = "No exercises available"
            campo_traducao_frances.disabled = True
            pagina.update()
            return

        exercicio = exercicio or random.choice(opcoes)
        estado["exercicio_traducao"] = exercicio
        texto_frase_ingles.value = exercicio["en"]
        texto_origem_traducao.value = exercicio["origem"]
        campo_traducao_frances.value = ""
        campo_traducao_frances.disabled = False
        texto_feedback_traducao.value = ""
        texto_gabarito_traducao.value = ""
        botao_revelar_traducao.visible = True
        botao_tentar_novamente_traducao.visible = False
        botao_pular_traducao.visible = True
        botao_conferir_traducao.visible = True
        botao_proxima_traducao.visible = False
        pagina.update()

    def finalizar_traducao():
        campo_traducao_frances.disabled = True
        botao_revelar_traducao.visible = False
        botao_pular_traducao.visible = False
        botao_conferir_traducao.visible = False
        botao_proxima_traducao.visible = True

    def conferir_traducao(e=None):
        exercicio = estado["exercicio_traducao"]
        if not exercicio:
            return
        resultado = avaliar_resposta(campo_traducao_frances.value, exercicio["fr"])
        if resultado["status"] == "vazio":
            texto_feedback_traducao.value = "escreva uma tradução primeiro."
            texto_feedback_traducao.color = cor("erro")
            pagina.update()
            return

        if resultado["status"] == "certo":
            texto_feedback_traducao.value = "certo! 🌸"
            texto_feedback_traducao.color = cor("acerto")
        elif resultado["status"] == "quase":
            texto_feedback_traducao.value = "quase, mas ainda está errado. " + explicar_diferenca(resultado)
            texto_feedback_traducao.color = cor("erro")
        else:
            texto_feedback_traducao.value = "errado. compare com a resposta correta."
            texto_feedback_traducao.color = cor("erro")

        progresso.registrar_frase(exercicio, resultado["status"] == "certo")
        texto_gabarito_traducao.value = f"resposta: {exercicio['fr']}"
        finalizar_traducao()
        pagina.update()

    def revelar_traducao(e=None):
        exercicio = estado["exercicio_traducao"]
        if not exercicio:
            return
        texto_feedback_traducao.value = "resposta mostrada."
        texto_feedback_traducao.color = cor("texto_secundario")
        texto_gabarito_traducao.value = f"resposta: {exercicio['fr']}"
        finalizar_traducao()
        botao_tentar_novamente_traducao.visible = True
        pagina.update()

    def tentar_novamente_traducao(e=None):
        campo_traducao_frances.value = ""
        campo_traducao_frances.disabled = False
        texto_feedback_traducao.value = ""
        texto_gabarito_traducao.value = ""
        botao_revelar_traducao.visible = True
        botao_tentar_novamente_traducao.visible = False
        botao_pular_traducao.visible = True
        botao_conferir_traducao.visible = True
        botao_proxima_traducao.visible = False
        pagina.update()

    campo_traducao_frances.on_submit = conferir_traducao
    botao_conferir_traducao.on_click = conferir_traducao
    botao_revelar_traducao.on_click = revelar_traducao
    botao_tentar_novamente_traducao.on_click = tentar_novamente_traducao
    botao_pular_traducao.on_click = preparar_traducao
    botao_proxima_traducao.on_click = preparar_traducao

    async def acompanhar_posicao_em_loop():
        while True:
            await asyncio.sleep(0.4)
            try:
                if not estado["tocando"]:
                    continue

                if not pygame.mixer.music.get_busy():
                    estado["tocando"] = False
                    estado["reproducao_iniciada"] = False
                    estado["offset_pygame"] = 0.0
                    estado["fim_trecho_ditado"] = None
                    botao_play_pause.icon = ft.Icons.PLAY_ARROW_ROUNDED

                    # no ditado, o áudio acabar é só o fim do último trecho
                    proxima = None if estado["modo"] == MODO_DITADO else escolher_proxima_musica()
                    if proxima:
                        await selecionar_musica(proxima)
                        await ao_clicar_play_pause(None)
                    pagina.update()
                    continue

                posicao_segundos = estado["offset_pygame"] + pygame.mixer.music.get_pos() / 1000
                if (
                    estado["modo"] == MODO_DITADO
                    and estado["fim_trecho_ditado"] is not None
                    and posicao_segundos >= estado["fim_trecho_ditado"]
                ):
                    pygame.mixer.music.stop()
                    estado["tocando"] = False
                    estado["reproducao_iniciada"] = False
                    estado["fim_trecho_ditado"] = None
                    botao_play_pause.icon = ft.Icons.PLAY_ARROW_ROUNDED
                    pagina.update()
                    continue
                await atualizar_posicao(posicao_segundos)
                pagina.update()
            except Exception as erro:
                print(f"acompanhar_posicao_em_loop: erro ignorado nesse tick: {erro!r}", flush=True)

    botao_play_pause.on_click = ao_clicar_play_pause
    botao_proximo.on_click = ao_clicar_proximo
    botao_anterior.on_click = ao_clicar_anterior
    botao_aleatorio.on_click = ao_clicar_aleatorio
    slider_progresso.on_change_end = ao_arrastar_slider
    pagina.run_task(acompanhar_posicao_em_loop)

    campo_url_spotdl = ft.TextField(
        hint_text="link do spotify",
        text_size=12,
        dense=True,
        border_radius=8,
        bgcolor=cor("cartao"),
        expand=True,
    )

    texto_status_download = ft.Text("", size=11, color=cor("texto_secundario"))
    progresso_download = ft.ProgressRing(width=16, height=16, stroke_width=2, visible=False)

    def ao_favoritar(musica: dict):
        musica["favorito"] = not musica["favorito"]
        salvar_metadados_no_arquivo(musica["caminho_do_json"], favorito=musica["favorito"])
        redesenhar_lista_de_musicas()
        if estado["musica_selecionada"] and estado["musica_selecionada"]["caminho_do_json"] == musica["caminho_do_json"]:
            botao_favoritar_player.icon = ft.Icons.FAVORITE_ROUNDED if musica["favorito"] else ft.Icons.FAVORITE_BORDER_ROUNDED
            botao_favoritar_player.icon_color = cor("destaque") if musica["favorito"] else cor("texto_secundario")
        pagina.update()

    estado_menu_musica = {"atual": None}

    def fechar_menu_contexto():
        menu_contexto_musica.visible = False
        capturador_fechar_menu.visible = False
        pagina.update()

    def favoritar_do_menu(ev):
        musica = estado_menu_musica["atual"]
        fechar_menu_contexto()
        if musica:
            ao_favoritar(musica)

    def excluir_do_menu(ev):
        musica = estado_menu_musica["atual"]
        fechar_menu_contexto()
        if musica:
            pagina.run_task(confirmar_exclusao_musica, musica)

    texto_titulo_menu = ft.Text(
        "", size=13, font_family=FONTE_CORPO, color=cor("texto_secundario"),
        no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS,
    )
    icone_favoritar_menu = ft.Icon(ft.Icons.FAVORITE_BORDER_ROUNDED, size=17, color=cor("destaque"))
    texto_favoritar_menu = ft.Text("favoritar", size=14, font_family=FONTE_CORPO, color=cor("destaque"))
    icone_excluir_menu = ft.Icon(ft.Icons.DELETE_OUTLINE_ROUNDED, size=17, color=cor("erro"))
    texto_excluir_menu = ft.Text("excluir música", size=14, font_family=FONTE_CORPO, color=cor("erro"))

    capturador_fechar_menu = ft.GestureDetector(
        visible=False, expand=True,
        on_tap=lambda e: fechar_menu_contexto(),
        on_secondary_tap=lambda e: fechar_menu_contexto(),
    )

    menu_contexto_musica = ft.Container(
        visible=False,
        width=220,
        border_radius=14,
        bgcolor=cor("cartao"),
        padding=ft.Padding.symmetric(horizontal=6, vertical=8),
        shadow=ft.BoxShadow(blur_radius=20, spread_radius=-2, offset=ft.Offset(0, 6), color=cor("sombra")),
        content=ft.Column(
            tight=True, spacing=2,
            controls=[
                ft.Container(padding=ft.Padding.symmetric(horizontal=12, vertical=4), content=texto_titulo_menu),
                ft.Container(
                    padding=ft.Padding.symmetric(horizontal=12, vertical=9), border_radius=10, ink=True,
                    on_click=favoritar_do_menu,
                    content=ft.Row(spacing=10, controls=[icone_favoritar_menu, texto_favoritar_menu]),
                ),
                ft.Container(
                    padding=ft.Padding.symmetric(horizontal=12, vertical=9), border_radius=10, ink=True,
                    on_click=excluir_do_menu,
                    content=ft.Row(spacing=10, controls=[icone_excluir_menu, texto_excluir_menu]),
                ),
            ],
        ),
    )

    def mostrar_menu_contexto_musica(e, musica: dict):
        estado_menu_musica["atual"] = musica
        texto_titulo_menu.value = musica["titulo"]
        icone_favoritar_menu.icon = ft.Icons.FAVORITE_ROUNDED if musica["favorito"] else ft.Icons.FAVORITE_BORDER_ROUNDED
        texto_favoritar_menu.value = "remover dos favoritos" if musica["favorito"] else "favoritar"

        largura_janela = pagina.window.width or 1100
        altura_janela = pagina.window.height or 780
        largura_menu, altura_menu = 220, 130

        x = e.global_position.x if getattr(e, "global_position", None) else 320
        y = e.global_position.y if getattr(e, "global_position", None) else 100

        menu_contexto_musica.left = max(8, min(x + 8, largura_janela - largura_menu - 10))
        menu_contexto_musica.top = max(8, min(y, altura_janela - altura_menu - 10))
        menu_contexto_musica.visible = True
        capturador_fechar_menu.visible = True
        pagina.update()

    async def confirmar_exclusao_musica(musica: dict):
        def excluir(e):
            pagina.pop_dialog()
            if (
                estado["musica_selecionada"]
                and estado["musica_selecionada"]["caminho_do_json"] == musica["caminho_do_json"]
            ):
                pygame.mixer.music.stop()
                pygame.mixer.music.unload()  # sem isso o Windows não deixa apagar o mp3
                estado["musica_selecionada"] = None
                estado["tocando"] = False
                estado["reproducao_iniciada"] = False
                titulo_musica_texto.value = "selecione uma música"
                artista_musica_texto.value = ""
                titulo_mini_texto.value = "selecione uma música"
                artista_mini_texto.value = ""
                capa_musica_cabecalho.content = icone_capa_padrao(32)
                capa_mini.content = icone_capa_padrao(22)
                botao_play_pause.icon = ft.Icons.PLAY_ARROW_ROUNDED
                slider_progresso.value = 0
                texto_tempo_atual.value = texto_tempo_total.value = "00:00"
                coluna_letra.controls.clear()
                coluna_letra_ouvir.controls.clear()
            if not excluir_pasta_da_musica(musica["pasta"]):
                texto_status_download.value = f"não consegui excluir '{musica['titulo']}'."
                texto_status_download.color = cor("erro")
            atualizar_lista_de_musicas_ui()
            pagina.update()

        def cancelar(e):
            pagina.pop_dialog()
            pagina.update()

        pagina.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("excluir música?", font_family=FONTE_CORPO, color=cor("texto_principal")),
                content=ft.Text(
                    f"isso apaga o áudio e a letra de '{musica['titulo']}' pra sempre.",
                    font_family=FONTE_CORPO, color=cor("texto_secundario"),
                ),
                actions=[
                    ft.TextButton("cancelar", on_click=cancelar),
                    ft.Button("excluir", on_click=excluir, bgcolor=cor("erro"), color="white"),
                ],
            )
        )
        pagina.update()

    def criar_item_de_musica(musica: dict):
        eh_atual = (
            estado["musica_selecionada"] is not None
            and estado["musica_selecionada"]["caminho_do_json"] == musica["caminho_do_json"]
        )
        tem_audio = bool(musica.get("caminho_audio"))

        corpo = ft.Container(
            padding=ft.Padding.symmetric(horizontal=6, vertical=8),
            border_radius=16,
            bgcolor=cor("cartao_claro") if eh_atual else None,
            ink=True,
            content=ft.Row(
                spacing=6,
                controls=[
                    ft.IconButton(
                        icon=ft.Icons.FAVORITE_ROUNDED if musica["favorito"] else ft.Icons.FAVORITE_BORDER_ROUNDED,
                        icon_color=cor("destaque") if musica["favorito"] else cor("texto_secundario"),
                        icon_size=16,
                        on_click=lambda e, m=musica: ao_favoritar(m),
                    ),
                    ft.Icon(
                        ft.Icons.GRAPHIC_EQ_ROUNDED if eh_atual else ft.Icons.MUSIC_NOTE_ROUNDED,
                        color=cor("destaque") if eh_atual else cor("texto_secundario"),
                        size=18,
                    ),
                    ft.Column(
                        expand=True,
                        spacing=0,
                        controls=[
                            ft.Text(
                                musica["titulo"],
                                size=13,
                                weight=ft.FontWeight.W_600,
                                color=cor("destaque") if eh_atual else cor("texto_principal"),
                                no_wrap=True,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Text(musica["artista"], color=cor("texto_secundario"), size=11, no_wrap=True),
                        ],
                    ),
                    *([] if tem_audio else [ft.Icon(ft.Icons.MUSIC_OFF_ROUNDED, color=cor("texto_secundario"), size=14)]),
                ],
            ),
        )

        if pode_reordenar():
            corpo.content.controls.append(ft.ReorderableDragHandle(
                content=ft.Icon(ft.Icons.DRAG_INDICATOR_ROUNDED, color=cor("texto_secundario"), size=16),
                mouse_cursor=ft.MouseCursor.GRAB,
            ))

        return ft.GestureDetector(
            key=musica["caminho_do_json"],
            on_tap=lambda e, m=musica: pagina.run_task(selecionar_musica, m),
            on_secondary_tap_down=lambda e, m=musica: mostrar_menu_contexto_musica(e, m),
            content=corpo,
        )

    def ordenar_musicas(musicas: list[dict]) -> list[dict]:
        if estado["ordenar_alfabeticamente"]:
            return sorted(musicas, key=lambda m: normalizar_para_comparar(m["titulo"]))
        return sorted(musicas, key=lambda m: (not m["favorito"], m["ordem"]))

    def obter_musicas_exibidas() -> list[dict]:
        filtro = normalizar_para_comparar(estado["filtro_busca"])
        musicas_filtradas = [
            musica for musica in lista_de_musicas
            if not filtro
            or filtro in normalizar_para_comparar(musica["titulo"])
            or filtro in normalizar_para_comparar(musica["artista"])
        ]

        return ordenar_musicas(musicas_filtradas)

    def redesenhar_lista_de_musicas():
        musicas_exibidas = obter_musicas_exibidas()
        coluna_musicas.controls = [criar_item_de_musica(musica) for musica in musicas_exibidas]

        if not musicas_exibidas:
            coluna_musicas.controls.append(
                ft.Container(
                    key="vazio",
                    content=ft.Text("nenhuma música encontrada", size=15, font_family=FONTE_CORPO, color=cor("texto_secundario"), italic=True),
                )
            )

    def pode_reordenar() -> bool:
        return not estado["filtro_busca"] and not estado["ordenar_alfabeticamente"]

    def ao_reordenar_musicas(e: ft.OnReorderEvent):
        if not pode_reordenar():
            return

        musicas_exibidas = obter_musicas_exibidas()
        if e.old_index >= len(musicas_exibidas) or e.new_index >= len(musicas_exibidas):
            return

        musica_movida = musicas_exibidas.pop(e.old_index)
        musicas_exibidas.insert(e.new_index, musica_movida)

        for indice, musica in enumerate(musicas_exibidas):
            if musica["ordem"] != indice:
                musica["ordem"] = indice
                salvar_metadados_no_arquivo(musica["caminho_do_json"], ordem=indice)

        redesenhar_lista_de_musicas()
        pagina.update()

    def atualizar_lista_de_musicas_ui():
        nonlocal lista_de_musicas
        # o player e o diálogo guardam o dict da música atual: a lista nova precisa usar o mesmo
        atual = estado["musica_selecionada"]
        lista_de_musicas = [
            atual if atual and musica["caminho_do_json"] == atual["caminho_do_json"] else musica
            for musica in carregar_lista_de_musicas()
        ]
        redesenhar_lista_de_musicas()
        pagina.update()

    def criar_letra_json_se_necessario(pasta_da_musica: Path) -> bool:
        caminho_json = pasta_da_musica / "letra.json"
        if caminho_json.exists():
            return True

        titulo, artista = extrair_titulo_e_artista(pasta_da_musica.name)
        texto_lrc = buscar_letra_sincronizada(titulo, artista, duracao_do_audio(pasta_da_musica / "audio.mp3"))

        if not texto_lrc:
            return False

        linhas = analisar_texto_lrc(texto_lrc)
        traduzir_linhas(linhas, traduzir_automaticamente=True)
        # relê a cada música: num álbum, as palavras da faixa anterior já contam
        vocabulario = montar_vocabulario(linhas, True, vocabulario_conhecido(carregar_lista_de_musicas()))

        dados_da_musica = {
            "titulo": titulo,
            "artista": artista,
            "arquivo_audio": "audio.mp3",
            "linhas": linhas,
            "vocabulario": vocabulario,
        }
        salvar_json(caminho_json, dados_da_musica)
        return True

    def traducao_completa(pasta: Path) -> bool:
        linhas = json.loads((pasta / "letra.json").read_text(encoding="utf-8"))["linhas"]
        return all(linha.get("pt") and linha.get("en") for linha in linhas)

    def executar_download(url: str):
        pasta_destino = PASTA_MUSICAS
        pasta_destino.mkdir(exist_ok=True)

        pastas_antes = {p.name for p in pasta_destino.iterdir() if p.is_dir()}

        try:
            with tempfile.TemporaryDirectory() as pasta_temporaria:
                relatorio = Path(pasta_temporaria) / "baixadas.spotdl"
                comando = [
                    "spotdl", url,
                    "--output", str(pasta_destino / "{artist} - {title}" / "audio"),
                    "--format", "mp3",
                    "--save-file", str(relatorio),
                ]
                resultado = subprocess.run(comando, capture_output=True, text=True, encoding="utf-8", errors="replace")
                musicas_do_link = json.loads(relatorio.read_text(encoding="utf-8")) if relatorio.exists() else []
            if resultado.returncode == 0:
                pastas_depois = {p.name for p in pasta_destino.iterdir() if p.is_dir()}
                pastas_novas = pastas_depois - pastas_antes

                sucesso = 0
                falhas = 0
                sem_traducao = 0
                for nome_da_pasta in pastas_novas | pastas_pendentes(pasta_destino, musicas_do_link):
                    pasta = pasta_destino / nome_da_pasta
                    if criar_letra_json_se_necessario(pasta):
                        sucesso += 1
                        sem_traducao += not traducao_completa(pasta)
                    else:
                        falhas += 1
                        if nome_da_pasta in pastas_novas:
                            shutil.rmtree(pasta, ignore_errors=True)

                partes_mensagem = []
                if sucesso:
                    partes_mensagem.append(f"{sucesso} música(s) baixada(s){'' if sem_traducao else ' e traduzida(s)'}!")
                if sem_traducao:
                    partes_mensagem.append(f"tradução incompleta em {sem_traducao}: rode traduzir_musicas.py depois.")
                if falhas:
                    partes_mensagem.append(f"{falhas} sem letra encontrada.")
                texto_status_download.value = " ".join(partes_mensagem) if partes_mensagem else "download concluído!"
                texto_status_download.color = cor("acerto") if sucesso or not falhas else cor("erro")
                atualizar_lista_de_musicas_ui()
            else:
                texto_status_download.value = "erro no download."
                texto_status_download.color = cor("erro")
        except FileNotFoundError:
            texto_status_download.value = "spotdl não encontrado."
            texto_status_download.color = cor("erro")
        except Exception as erro:
            print(f"executar_download: {erro!r}", flush=True)
            texto_status_download.value = "algo deu errado no download."
            texto_status_download.color = cor("erro")
        finally:
            progresso_download.visible = False
            botao_baixar.disabled = False
            pagina.update()

    def iniciar_download_spotdl(e):
        url = campo_url_spotdl.value.strip()
        if not url:
            return

        texto_status_download.value = "baixando..."
        texto_status_download.color = cor("destaque")
        progresso_download.visible = True
        botao_baixar.disabled = True
        campo_url_spotdl.value = ""
        pagina.update()

        threading.Thread(target=executar_download, args=(url,), daemon=True).start()

    botao_baixar = ft.IconButton(
        icon=ft.Icons.DOWNLOAD_ROUNDED,
        icon_color=cor("destaque"),
        tooltip="baixar música, álbum ou playlist via spotdl",
        on_click=iniciar_download_spotdl,
    )

    secao_spotdl = criar_cartao(
        "baixar música",
        ft.Column([
            ft.Row([campo_url_spotdl, botao_baixar]),
            ft.Row([progresso_download, texto_status_download], spacing=8),
        ], spacing=6),
    )

    coluna_musicas = ft.ReorderableListView(
        expand=True, spacing=2, on_reorder=ao_reordenar_musicas, show_default_drag_handles=False,
    )

    def ao_digitar_busca(e):
        estado["filtro_busca"] = e.control.value
        redesenhar_lista_de_musicas()
        pagina.update()

    campo_busca = ft.TextField(
        hint_text="pesquisar música",
        text_size=15,
        dense=True,
        border_radius=30,
        border_color="transparent",
        filled=True,
        fill_color=cor("palavra_clicavel"),
        prefix_icon=ft.Icons.SEARCH_ROUNDED,
        on_change=ao_digitar_busca,
    )

    def ao_alternar_ordem_alfabetica(e):
        estado["ordenar_alfabeticamente"] = not estado["ordenar_alfabeticamente"]
        botao_ordem_alfabetica.icon_color = cor("destaque") if estado["ordenar_alfabeticamente"] else cor("texto_secundario")
        redesenhar_lista_de_musicas()
        pagina.update()

    botao_ordem_alfabetica = ft.IconButton(
        icon=ft.Icons.SORT_BY_ALPHA_ROUNDED,
        icon_color=cor("texto_secundario"),
        icon_size=18,
        tooltip="ordenar alfabeticamente",
        on_click=ao_alternar_ordem_alfabetica,
    )

    botao_tema = ft.IconButton(
        icon=ft.Icons.LIGHT_MODE_ROUNDED if estado["escuro"] else ft.Icons.DARK_MODE_ROUNDED,
        icon_color=cor("texto_secundario"),
        icon_size=20,
        tooltip="alternar tema",
        on_click=lambda e: alternar_tema(e),
    )

    def ao_abrir_curso_defi(e):
        mudar_modo(MODO_OUVIR if estado["modo"] == MODO_DEFI else MODO_DEFI)

    botao_curso_defi = ft.Container(
        border_radius=18,
        bgcolor=cor("destaque"),
        padding=ft.Padding.symmetric(horizontal=14, vertical=12),
        ink=True,
        on_click=ao_abrir_curso_defi,
        content=ft.Row(
            spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Column(
                    spacing=0,
                    controls=[
                        ft.Text("parcours défi", size=14, font_family=FONTE_CORPO, weight=ft.FontWeight.W_600, color="white"),
                        ft.Text("curso interativo", size=11, color=ft.Colors.with_opacity(0.85, "white")),
                    ],
                ),
            ],
        ),
    )

    barra_lateral = ft.Container(
        width=300,
        bgcolor=cor("fundo_lateral"),
        padding=12,
        border=ft.Border.only(right=ft.BorderSide(1, cor("sombra"))),
        content=ft.Column(
            controls=[
                ft.Container(
                    padding=ft.Padding.only(left=6, top=2, bottom=10),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text("˚₊· frenchlingo ·₊˚", size=20, font_family=FONTE_TITULO, weight=ft.FontWeight.W_600, color=cor("destaque")),
                            botao_tema,
                        ],
                    ),
                ),
                botao_curso_defi,
                ft.Container(height=10),
                ft.Row(controls=[ft.Container(content=campo_busca, expand=True), botao_ordem_alfabetica], spacing=4),
                ft.Container(height=10),
                secao_spotdl,
                ft.Container(height=14),
                criar_cartao("minhas músicas", coluna_musicas, expandir=True),
            ],
            expand=True,
        ),
    )

    barra_agora_tocando = criar_cartao(
        "tocando agora",
        ft.Row(
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Row(
                    width=280, spacing=8,
                    controls=[
                        capa_mini,
                        ft.Column([titulo_mini_texto, artista_mini_texto], spacing=0, expand=True),
                        botao_favoritar_player,
                        botao_excluir_player,
                    ],
                ),
                ft.Column(
                    expand=True,
                    spacing=2,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Row(
                            spacing=4, alignment=ft.MainAxisAlignment.CENTER,
                            controls=[botao_aleatorio, botao_anterior, botao_play_pause, botao_proximo],
                        ),
                        ft.Row(spacing=6, controls=[texto_tempo_atual, slider_progresso, texto_tempo_total]),
                    ],
                ),
                ft.Row(
                    width=280, spacing=6, alignment=ft.MainAxisAlignment.END,
                    controls=[ft.Icon(ft.Icons.VOLUME_UP_ROUNDED, color=cor("texto_secundario"), size=15), slider_volume],
                ),
            ],
        ),
        compacto=True,
    )

    janela_letra = criar_cartao(
        "letra", ft.Column(expand=True, controls=[coluna_letra, coluna_letra_ouvir]), expandir=True,
    )
    def ao_digitar_busca_palavras(e):
        estado["filtro_palavras"] = e.control.value
        atualizar_lista_de_palavras_aprendidas()
        pagina.update()

    campo_busca_palavras = ft.TextField(
        hint_text="pesquisar palavra aprendida",
        text_size=15,
        dense=True,
        border_radius=30,
        border_color="transparent",
        filled=True,
        fill_color=cor("palavra_clicavel"),
        prefix_icon=ft.Icons.SEARCH_ROUNDED,
        on_change=ao_digitar_busca_palavras,
    )

    janela_palavras_aprendidas = criar_cartao(
        "palavras aprendidas",
        ft.Column(expand=True, spacing=8, controls=[campo_busca_palavras, coluna_palavras_aprendidas]),
        expandir=True,
    )
    janela_palavras_aprendidas.visible = False

    cabecalho_musica = ft.Row(
        [capa_musica_cabecalho, ft.Column([titulo_musica_texto, artista_musica_texto, aviso_audio_texto], spacing=2)], spacing=16
    )
    linha_auxiliar_estudo = ft.Row([linha_seletor_de_idioma, ft.Container(expand=True), texto_placar])
    linha_switch_seguir = ft.Row([switch_seguir_letra])
    cartao_traducao = criar_cartao("tradução", painel_traducao)

    area_principal = ft.Container(
        expand=True,
        padding=25,
        content=ft.Column(
            expand=True,
            spacing=14,
            controls=[
                cabecalho_musica,
                linha_seletor_de_modo,
                linha_auxiliar_estudo,
                painel_defi.controle,
                janela_letra,
                painel_ditado,
                painel_traduzir,
                janela_palavras_aprendidas,
                linha_switch_seguir,
                cartao_traducao,
            ],
        ),
    )

    def aplicar_tema():
        """Troca as cores no lugar, sem remontar a tela: assim nenhuma resposta digitada se perde."""
        antiga, nova = (PALETA["claro"], PALETA["escuro"]) if estado["escuro"] else (PALETA["escuro"], PALETA["claro"])
        mapa = {antiga[chave]: nova[chave] for chave in nova if antiga[chave] != nova[chave]}
        # a lista é refeita, não recolorida: o Flet compara o item antigo com o novo de mesma "key" e,
        # se o antigo já tiver a cor nova, conclui que nada mudou e deixa a cor velha na tela
        coluna_musicas.controls = []
        trocar_cores(raiz, mapa)
        trocar_cores(dialogo_palavra, mapa)
        redesenhar_lista_de_musicas()
        barra_lateral.bgcolor = cor("fundo_lateral")  # no claro tem a mesma cor dos cartões
        pagina.bgcolor = cor("fundo")
        pagina.theme_mode = ft.ThemeMode.DARK if estado["escuro"] else ft.ThemeMode.LIGHT
        botao_tema.icon = ft.Icons.LIGHT_MODE_ROUNDED if estado["escuro"] else ft.Icons.DARK_MODE_ROUNDED

    def alternar_tema(e):
        estado["escuro"] = not estado["escuro"]
        aplicar_tema()
        pagina.update()

    def simbolo_decorativo(texto: str, tamanho: int, angulo: float, **posicao):
        return ft.Container(
            **posicao,
            rotate=ft.Rotate(angulo),
            opacity=0.32,
            content=ft.Text(texto, size=tamanho, color=cor("destaque")),
        )

    def criar_borrao(cor_blob: str, tamanho: int, opacidade: float, **posicao):
        return ft.Container(
            **posicao,
            width=tamanho, height=tamanho,
            border_radius=tamanho,
            blur=70,
            gradient=ft.RadialGradient(
                colors=[ft.Colors.with_opacity(opacidade, cor_blob), ft.Colors.with_opacity(0, cor_blob)],
            ),
        )

    camada_fundo = ft.Stack(
        expand=True,
        controls=[
            criar_borrao("#5b8ff9", 520, 0.30, top=-140, left=-120),
            criar_borrao("#ff8fc4", 620, 0.28, top=120, left=260),
            criar_borrao("#a78bfa", 560, 0.26, bottom=-160, right=-120),
            criar_borrao("#ff8fc4", 420, 0.18, bottom=40, left=560),
            criar_borrao("#5b8ff9", 380, 0.16, top=260, right=80),
        ],
    )

    camada_decorativa = ft.Stack(
        expand=True,
        controls=[
            simbolo_decorativo("⋆.ೃ࿔🌸*:･", 22, -0.05, top=16, left=320),
            simbolo_decorativo("ִֶָ𓂃 ࣪˖", 24, 0.08, top=70, right=50),
            simbolo_decorativo("ִֶָ🐇་༘࿐", 22, 0.05, bottom=130, left=330),
            simbolo_decorativo("⋆˚꩜｡", 26, -0.08, bottom=110, right=70),
            simbolo_decorativo("⋆˚꩜｡", 18, 0.1, top=380, left=8),
        ],
    )

    raiz = ft.Stack(
        expand=True,
        controls=[
            camada_fundo,
            camada_decorativa,
            ft.Column(
                expand=True,
                spacing=0,
                controls=[
                    ft.Row(expand=True, spacing=0, controls=[barra_lateral, area_principal]),
                    barra_agora_tocando,
                ],
            ),
            capturador_fechar_menu,
            menu_contexto_musica,
        ],
    )
    pagina.add(raiz)

    redesenhar_seletores()
    atualizar_lista_de_musicas_ui()

    pagina.update()


if __name__ == "__main__":
    ft.run(main)
