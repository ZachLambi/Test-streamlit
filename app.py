"""
app.py — Point d'entrée / routeur du dashboard BDD universelle
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Structure multi-pages (st.Page / st.navigation, 14 juillet 2026) — remplace
l'ancien app.py à onglet unique (st.tabs, un onglet par source). Deux
sections dans la navigation :

  Explorateur de données   — ISQ / CIMT / Census / BACI, filtres génériques
                              (flux, géographie, produits, métriques),
                              extraction à la demande. Logique partagée
                              dans explorateur_commun.py, une page mince
                              par source dans pages/explorateur_*.py.

  Rapports sectoriels      — analyses pré-configurées, pas de filtres
                              génériques (la logique métier est déjà
                              décidée dans le script sous-jacent). Portrait
                              défense pour l'instant (pages/portrait_defense.py,
                              emplacement réservé — intégration du script à
                              venir), d'autres pourront suivre (aérospatiale,
                              énergie... cohérent avec les secteurs déjà
                              couverts par le skill veille-sectorielle-qc).

Ce fichier ne contient plus lui-même l'UI d'un onglet — seulement les
éléments COMMUNS à toutes les pages (config de page, titre global, avis
mode test/référentiel géo, sélecteur de devise d'affichage — CAD/USD/
native, voir donnees.convertir_devise()), affichés au-dessus du widget de
navigation, puis le routeur proprement dit.

Ce fichier suppose donnees.py, export.py et explorateur_commun.py dans le
même dossier, et un sous-dossier pages/ contenant les scripts de chaque
page.
"""

import streamlit as st

from donnees import MODE_TEST, REFERENTIEL_GEO_DISPONIBLE, TAUX_CHANGE_DISPONIBLE

st.set_page_config(page_title="BDD Universelle", layout="wide", initial_sidebar_state="expanded")

# Sidebar toujours agrandie à son max — deux volets :
#   1. initial_sidebar_state="expanded" ci-dessus : ne démarre jamais repliée
#      (comportement par défaut "auto" pouvait la replier sur petit écran).
#   2. CSS ci-dessous : largeur fixe généreuse plutôt que la largeur par
#      défaut de Streamlit (assez étroite, changée encore récemment en
#      1.46 -- voir issue streamlit/streamlit#11980). min-width == max-width
#      empêche aussi le redimensionnement manuel (glisser le bord) de la
#      rétrécir par accident.
st.markdown(
    """
    <style>
    [data-testid="stSidebar"] {
        min-width: 440px !important;
        max-width: 440px !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("Base de données commerciale universelle")
st.caption("ISQ · CIMT · Census · BACI — extraction unifiée, calculs préconfigurés, export prêt à l'emploi")

if MODE_TEST:
    st.info(
        "🧪 Mode test — aucune vraie donnée trouvée, l'app utilise des données "
        "synthétiques pour valider l'interface. Les valeurs affichées ne sont pas réelles.",
        icon="🧪",
    )

if not REFERENTIEL_GEO_DISPONIBLE:
    st.caption(
        "ℹ️ Référentiel géographique non trouvé (referentiel_geo.csv) — "
        "les partenaires s'affichent par code plutôt que par nom."
    )

# ── Devise d'affichage — RÉGLAGE GLOBAL, pas par page ────────────────────────
# key="devise_affichage" -> st.session_state["devise_affichage"], lu par
# chaque page (via explorateur_commun.py) pour convertir 'valeur' avant
# tout calcul de métrique (variation/TCAC/part de marché/rang doivent
# porter sur la devise AFFICHÉE, pas sur un mélange devise native + devise
# choisie -- voir convertir_devise() dans donnees.py).
#
# Dans la SIDEBAR (pas le corps principal) -- affiché au-dessus de la
# navigation, donc visible sur toutes les pages sans dupliquer un sélecteur
# "sous le titre" de chaque page individuelle.
#
# "Native (par source)" reste le défaut -- comportement inchangé tant que
# personne ne demande explicitement une conversion. Désactivé (options
# réduites à Native seulement) si taux_change_cad_usd.csv est introuvable,
# plutôt que d'offrir un choix qui échouerait silencieusement.
with st.sidebar:
    with st.container(border=True):
        st.markdown("**Devise d'affichage**")
        if TAUX_CHANGE_DISPONIBLE:
            st.radio(
                "Devise d'affichage", label_visibility="collapsed",
                options=["Native (par source)", "CAD", "USD"],
                horizontal=True, key="devise_affichage",
                help="ISQ/CIMT sont nativement en CAD, Census/BACI en USD. "
                     "'Native' affiche chaque source dans sa devise d'origine (aucune "
                     "conversion). Choisir CAD ou USD convertit TOUTES les sources "
                     "vers cette devise, année par année, selon le taux de change "
                     "annuel moyen de la Banque du Canada.",
            )
        else:
            st.session_state.setdefault("devise_affichage", "Native (par source)")
            st.caption(
                "ℹ️ Taux de change non trouvé (taux_change_cad_usd.csv) — "
                "conversion de devise indisponible, chaque source s'affiche dans sa devise native."
            )

pages = {
    "Explorateur de données": [
        st.Page("pages/explorateur_isq.py", title="ISQ", icon="🍁"),
        st.Page("pages/explorateur_cimt.py", title="CIMT", icon="🍁"),
        st.Page("pages/explorateur_census.py", title="Census", icon="🇺🇸"),
        st.Page("pages/explorateur_baci.py", title="BACI", icon="🌐"),
    ],
    "Rapports sectoriels": [
        st.Page("pages/portrait_defense.py", title="Portrait défense", icon="🛡️"),
        st.Page("pages/rang_commercial.py", title="Rang commercial", icon="🏆"),
    ],
}

pg = st.navigation(pages, position="sidebar")
pg.run()