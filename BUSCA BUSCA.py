import io
import json
import re
from datetime import datetime
from typing import Any

import pandas as pd
import requests
import streamlit as st

st.set_page_config(
    page_title="Consulta de Endereços",
    page_icon="📍",
    layout="wide",
    initial_sidebar_state="expanded",
)

UFS = [
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO",
    "MA", "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI",
    "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO",
]

EXEMPLOS_CEP = [
    ("Praça da Sé · SP", "01001000"),
    ("Av. Paulista · SP", "01310100"),
    ("Centro · RJ", "20040020"),
    ("Esplanada · DF", "70150900"),
]


def normalizar_cep(valor: str) -> str:
    return re.sub(r"\D", "", valor or "")


def formatar_cep(cep: str) -> str:
    limpo = normalizar_cep(cep)
    if len(limpo) == 8:
        return f"{limpo[:5]}-{limpo[5:]}"
    return limpo


@st.cache_data(ttl=3600, show_spinner=False)
def buscar_por_cep(cep_limpo: str) -> dict[str, Any] | None:
    """Consulta BrasilAPI v2 (com coordenadas) e faz fallback automático para ViaCEP."""
    # 1. Tentativa via BrasilAPI v2 (inclui latitude/longitude quando disponível)
    try:
        resp = requests.get(
            f"https://brasilapi.com.br/api/cep/v2/{cep_limpo}",
            timeout=6,
        )
        if resp.status_code == 200:
            dados = resp.json()
            coords = (dados.get("location") or {}).get("coordinates") or {}
            lat = coords.get("latitude")
            lon = coords.get("longitude")
            resultado = {
                "cep": formatar_cep(dados.get("cep", cep_limpo)),
                "logradouro": dados.get("street") or "",
                "complemento": "",
                "bairro": dados.get("neighborhood") or "",
                "cidade": dados.get("city") or "",
                "uf": dados.get("state") or "",
                "ibge": "",
                "ddd": "",
                "lat": float(lat) if lat else None,
                "lon": float(lon) if lon else None,
                "fonte": "BrasilAPI v2",
            }
            # Enriquece IBGE/DDD via ViaCEP sem falhar caso indisponível
            try:
                v_resp = requests.get(
                    f"https://viacep.com.br/ws/{cep_limpo}/json/",
                    timeout=4,
                )
                if v_resp.status_code == 200:
                    v_dados = v_resp.json()
                    if not v_dados.get("erro"):
                        resultado["complemento"] = v_dados.get("complemento") or ""
                        resultado["ibge"] = v_dados.get("ibge") or ""
                        resultado["ddd"] = v_dados.get("ddd") or ""
            except requests.RequestException:
                pass
            return resultado
    except requests.RequestException:
        pass

    # 2. Fallback via ViaCEP
    try:
        resp = requests.get(
            f"https://viacep.com.br/ws/{cep_limpo}/json/",
            timeout=6,
        )
        if resp.status_code == 200:
            dados = resp.json()
            if dados.get("erro"):
                return None
            return {
                "cep": formatar_cep(dados.get("cep", cep_limpo)),
                "logradouro": dados.get("logradouro") or "",
                "complemento": dados.get("complemento") or "",
                "bairro": dados.get("bairro") or "",
                "cidade": dados.get("localidade") or "",
                "uf": dados.get("uf") or "",
                "ibge": dados.get("ibge") or "",
                "ddd": dados.get("ddd") or "",
                "lat": None,
                "lon": None,
                "fonte": "ViaCEP",
            }
    except requests.RequestException:
        pass

    return None


@st.cache_data(ttl=1800, show_spinner=False)
def buscar_por_rua(uf: str, cidade: str, rua: str) -> list[dict[str, Any]]:
    """Busca logradouros correspondentes via ViaCEP."""
    resp = requests.get(
        f"https://viacep.com.br/ws/{uf.strip()}/{cidade.strip()}/{rua.strip()}/json/",
        timeout=8,
    )
    resp.raise_for_status()
    dados = resp.json()
    if not isinstance(dados, list):
        return []
    return [
        {
            "cep": formatar_cep(item.get("cep", "")),
            "logradouro": item.get("logradouro") or "",
            "complemento": item.get("complemento") or "",
            "bairro": item.get("bairro") or "",
            "cidade": item.get("localidade") or "",
            "uf": item.get("uf") or "",
            "ibge": item.get("ibge") or "",
            "ddd": item.get("ddd") or "",
        }
        for item in dados
    ]


def registrar_historico(item: dict[str, Any]) -> None:
    historico = st.session_state.setdefault("historico", [])
    historico = [h for h in historico if h["cep"] != item["cep"]]
    historico.insert(
        0,
        {
            **item,
            "consultado_em": datetime.now().strftime("%H:%M"),
        },
    )
    st.session_state["historico"] = historico[:12]


def formatar_endereco_texto(item: dict[str, Any]) -> str:
    partes = [
        item.get("logradouro") or "Logradouro não informado",
        item.get("bairro"),
        f"{item.get('cidade')} - {item.get('uf')}",
        f"CEP {item.get('cep')}",
    ]
    return ", ".join([p for p in partes if p])


def inicializar_estado() -> None:
    st.session_state.setdefault("historico", [])
    st.session_state.setdefault("cep_resultado", None)
    st.session_state.setdefault("cep_input", "")


inicializar_estado()

# --- Barra Lateral: Histórico e Atalhos ---
with st.sidebar:
    st.subheader("Consultas recentes")
    historico = st.session_state["historico"]
    if not historico:
        st.caption("Os CEPs consultados nesta sessão aparecerão aqui.")
    else:
        for idx, item in enumerate(historico):
            label = f"{item['cep']} · {item['cidade']}/{item['uf']}"
            if st.button(label, key=f"hist_{idx}", use_container_width=True):
                st.session_state["cep_resultado"] = item
                st.session_state["cep_input"] = normalizar_cep(item["cep"])
                st.rerun()

        if st.button("Limpar histórico", type="secondary", use_container_width=True):
            st.session_state["historico"] = []
            st.toast("Histórico limpo.")
            st.rerun()

    st.divider()
    st.caption("Exemplos rápidos")
    for titulo, exemplo_cep in EXEMPLOS_CEP:
        if st.button(f"{titulo} ({formatar_cep(exemplo_cep)})", key=f"ex_{exemplo_cep}", use_container_width=True):
            res = buscar_por_cep(exemplo_cep)
            if res:
                st.session_state["cep_resultado"] = res
                st.session_state["cep_input"] = exemplo_cep
                registrar_historico(res)
                st.rerun()

# --- Cabeçalho Principal ---
st.title("Consulta de Endereços")
st.caption("Busque endereços brasileiros por CEP, nome da rua ou em lote via BrasilAPI e ViaCEP.")

modo = st.segmented_control(
    "Modo de busca",
    options=["Por CEP", "Por Rua", "Em Lote"],
    default="Por CEP",
    label_visibility="collapsed",
)

# --- MODO 1: BUSCA POR CEP ---
if modo == "Por CEP":
    with st.form("form_cep", clear_on_submit=False):
        col_input, col_btn = st.columns([4, 1], vertical_alignment="bottom")
        with col_input:
            cep_digitado = st.text_input(
                "CEP (com ou sem hífen)",
                value=st.session_state.get("cep_input", ""),
                placeholder="Ex.: 01001-000",
                max_chars=9,
            )
        with col_btn:
            enviado = st.form_submit_button("Buscar", type="primary", use_container_width=True)

    if enviado:
        cep_limpo = normalizar_cep(cep_digitado)
        if len(cep_limpo) != 8:
            st.error("CEP inválido. Informe exatamente 8 dígitos numéricos.")
        else:
            with st.spinner("Consultando bases oficiais..."):
                resultado = buscar_por_cep(cep_limpo)
            if resultado is None:
                st.warning(f"Nenhum endereço encontrado para o CEP {formatar_cep(cep_limpo)}.")
            else:
                st.session_state["cep_resultado"] = resultado
                st.session_state["cep_input"] = cep_limpo
                registrar_historico(resultado)
                st.toast(f"CEP {resultado['cep']} encontrado!")

    atual = st.session_state.get("cep_resultado")
    if atual:
        with st.container(border=True):
            topo_esq, topo_dir = st.columns([3, 1])
            with topo_esq:
                st.subheader(atual["logradouro"] or "CEP Único / Município")
                st.caption(
                    f"CEP {atual['cep']} · {atual['cidade']} - {atual['uf']} · Fonte: {atual['fonte']}"
                )
            with topo_dir:
                st.download_button(
                    "Baixar JSON",
                    data=json.dumps(atual, ensure_ascii=False, indent=2),
                    file_name=f"cep_{normalizar_cep(atual['cep'])}.json",
                    mime="application/json",
                    use_container_width=True,
                )

            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Bairro", atual["bairro"] or "—")
            c2.metric("Cidade / UF", f"{atual['cidade']} / {atual['uf']}")
            c3.metric("Código IBGE", atual["ibge"] or "—")
            c4.metric("DDD", atual["ddd"] or "—")

            st.caption("Endereço formatado para cópia")
            st.code(formatar_endereco_texto(atual), language=None)

            if atual.get("lat") is not None and atual.get("lon") is not None:
                df_mapa = pd.DataFrame([{"lat": atual["lat"], "lon": atual["lon"]}])
                st.map(df_mapa, zoom=15, use_container_width=True)

# --- MODO 2: BUSCA POR RUA ---
elif modo == "Por Rua":
    with st.form("form_rua"):
        col_uf, col_cid, col_rua, col_btn = st.columns([1, 2, 3, 1], vertical_alignment="bottom")
        with col_uf:
            uf = st.selectbox("UF", options=UFS, index=UFS.index("SP"))
        with col_cid:
            cidade = st.text_input("Cidade", placeholder="Ex.: São Paulo")
        with col_rua:
            rua = st.text_input("Logradouro", placeholder="Ex.: Paulista (mín. 3 letras)")
        with col_btn:
            buscar_rua = st.form_submit_button("Buscar", type="primary", use_container_width=True)

    if buscar_rua:
        if len(cidade.strip()) < 3 or len(rua.strip()) < 3:
            st.error("Informe pelo menos 3 caracteres para Cidade e Logradouro.")
        else:
            with st.spinner("Buscando logradouros..."):
                try:
                    lista = buscar_por_rua(uf, cidade, rua)
                    st.session_state["rua_resultados"] = lista
                except requests.RequestException:
                    st.error("Falha ao consultar o serviço ViaCEP. Tente novamente em instantes.")
                    st.session_state["rua_resultados"] = []

    resultados_rua = st.session_state.get("rua_resultados")
    if resultados_rua is not None:
        if len(resultados_rua) == 0:
            st.info("Nenhum logradouro encontrado para os critérios informados.")
        else:
            df = pd.DataFrame(resultados_rua)
            filtro_bairro = st.text_input(
                "Filtrar resultados por bairro ou trecho",
                placeholder="Digite para filtrar a tabela...",
            )
            if filtro_bairro.strip():
                termo = filtro_bairro.strip().lower()
                mascara = (
                    df["logradouro"].str.lower().str.contains(termo, na=False)
                    | df["bairro"].str.lower().str.contains(termo, na=False)
                    | df["cep"].str.contains(termo, na=False)
                )
                df_filtrado = df[mascara]
            else:
                df_filtrado = df

            st.caption(f"{len(df_filtrado)} de {len(df)} endereços exibidos")
            st.dataframe(
                df_filtrado[["cep", "logradouro", "complemento", "bairro", "cidade", "uf", "ddd"]],
                use_container_width=True,
                hide_index=True,
                column_config={
                    "cep": st.column_config.TextColumn("CEP", width="small"),
                    "logradouro": st.column_config.TextColumn("Logradouro", width="large"),
                    "complemento": st.column_config.TextColumn("Complemento", width="medium"),
                    "bairro": st.column_config.TextColumn("Bairro", width="medium"),
                    "cidade": st.column_config.TextColumn("Cidade", width="medium"),
                    "uf": st.column_config.TextColumn("UF", width="small"),
                    "ddd": st.column_config.TextColumn("DDD", width="small"),
                },
            )

            csv_buffer = io.StringIO()
            df_filtrado.to_csv(csv_buffer, index=False)
            st.download_button(
                "Exportar CSV",
                data=csv_buffer.getvalue().encode("utf-8-sig"),
                file_name=f"enderecos_{uf.lower()}.csv",
                mime="text/csv",
            )

# --- MODO 3: CONSULTA EM LOTE ---
else:
    texto_lote = st.text_area(
        "Cole vários CEPs (um por linha, ou separados por vírgula/ponto e vírgula)",
        placeholder="01001-000\n01310-100\n20040-020\n70150-900",
        height=140,
    )
    if st.button("Processar lote", type="primary"):
        tokens = [normalizar_cep(t) for t in re.split(r"[\s,;]+", texto_lote.strip()) if t.strip()]
        ceps_unicos = list(dict.fromkeys([t for t in tokens if t]))
        if not ceps_unicos:
            st.error("Informe ao menos um CEP para processar.")
        else:
            linhas = []
            progresso = st.progress(0, text="Consultando lote...")
            for i, cep_item in enumerate(ceps_unicos):
                if len(cep_item) != 8:
                    linhas.append({"cep": cep_item, "status": "Formato inválido", "logradouro": "", "bairro": "", "cidade": "", "uf": ""})
                else:
                    res = buscar_por_cep(cep_item)
                    if res:
                        linhas.append({"cep": res["cep"], "status": "Encontrado", "logradouro": res["logradouro"], "bairro": res["bairro"], "cidade": res["cidade"], "uf": res["uf"]})
                    else:
                        linhas.append({"cep": formatar_cep(cep_item), "status": "Não encontrado", "logradouro": "", "bairro": "", "cidade": "", "uf": ""})
                progresso.progress((i + 1) / len(ceps_unicos))
            progresso.empty()

            df_lote = pd.DataFrame(linhas)
            st.dataframe(df_lote, use_container_width=True, hide_index=True)
            st.download_button(
                "Baixar resultado em CSV",
                data=df_lote.to_csv(index=False).encode("utf-8-sig"),
                file_name="consulta_ceps_lote.csv",
                mime="text/csv",
            )
