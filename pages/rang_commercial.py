"""
Page — Rang commercial (QC / États américains)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Intégration réelle d'analyse_rang_commerce_v3.py, PORTÉE : Québec / État(s)
américain(s) seulement. Pays/Pays et Province/Pays viendront une fois
Comtrade réconcilié (voir resume_reconciliation_comtrade.txt).

UI v3 (20 juillet 2026, 2e refonte après retour utilisateur) :
  - Reprend la structure de exporter_excel_formate() du script original
    (section RÉSUMÉ + section Détail par produit avec médailles OR/ARGENT/
    BRONZE) plutôt qu'un classeur de données brutes.
  - st.tabs() DANS LA PAGE (pas la barre latérale) pour séparer Résumé /
    Détail par produit / Tendance / Données complètes.
  - Le graphique à barres a été retiré (jugé peu adapté pour communiquer
    un CLASSEMENT) -- remplacé par un graphique de TENDANCE du rang dans
    le temps (pertinent seulement si plusieurs années sont sélectionnées).
"""

import html as _html

import streamlit as st
import pandas as pd

import donnees as d
from rang_commercial_logique import (
    calculer_rangs, construire_detail_produit, construire_top10_produit,
    resume_stats, top25_sh4_isq, top_produits_isq, extraire_et_classer,
    classement_commerce_total, agreger_categorie, CATEGORIES_FIXES,
    STADES_INDUSTRIE_MINIERE,
)
from export import exporter_excel, exporter_csv

st.title("🏆 Rang commercial — Québec / États américains")
st.caption("Classement du Québec parmi les provinces et l'ensemble des fournisseurs "
           "d'un état américain — CIMT, Census, ISQ")

st.info(
    "Portée actuelle : Québec / État(s) américain(s) seulement. Le classement "
    "Pays/Pays et Province/Pays arrivera une fois la réconciliation Comtrade "
    "terminée.", icon="ℹ️",
)

# Fond légèrement plus foncé que le blanc par défaut pour le container des
# stats de rang (Rang 1 / Rang ≤ 3 / Rang moyen) -- but "outlined" visuellement
# du reste de l'onglet. Ciblé par préfixe de clé (rc_stats_rang_DE /
# rc_stats_rang_TI, un par flux/onglet) via [class*=...] plutôt qu'une classe
# exacte, pour couvrir les deux onglets Fournisseur/Client avec une seule règle.
st.markdown(
    """
    <style>
    div[class*="st-key-rc_stats_rang_"] {
        background-color: rgba(120, 130, 145, 0.16);
        border-radius: 0.6rem;
        padding: 0.9rem 1rem 0.3rem 1rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


_COULEURS_MEDAILLE = {1: ("#d4af37", "#ffffff"), 2: ("#9aa1ac", "#ffffff"), 3: ("#b08d57", "#ffffff")}


_COULEUR_HIGHLIGHT = "#1d6fd6"  # bleu -- QC dans les top10, ou #1 dans le top25 produits
_ICONE_HIGHLIGHT = "⚜️"


def _titre_produit(code: str, noms_produits: dict) -> str:
    """Titre lisible pour un code SH -- ajoute la description du
    référentiel_produits.csv si trouvée. Repli propre sur le code seul si
    le référentiel est absent ou ne connaît pas ce code précis."""
    description = noms_produits.get(str(code))
    if description:
        return f"SH {code} — {description}"
    return f"SH {code}"


def _html_leaderboard(lignes: list[dict], unite: str, libelle_colonne: str,
                       decimales: int = 0) -> str:
    """Rendu HTML type 'site web' (liste/leaderboard), réutilisé pour le
    top 10 par produit ET le top 25 produits -- remplace le st.dataframe,
    jugé trop lourd (mini-tableur avec en-têtes/scrollbar) pour une liste
    qu'on scanne d'un coup d'œil plutôt qu'on trie/exporte.

    Chaque élément de `lignes` est un dict :
      rang (int), titre (str), valeur (float),
      sous_titre (str, optionnel), highlight (bool, optionnel).
    Une ligne 'highlight' ressort par un fond bleu teinté + bordure gauche +
    icône ⚜️, pas seulement le texte -- pour rester visible même hors podium."""
    entete = (
        '<div style="display:flex; align-items:center; padding:0.2rem 0.6rem; '
        'font-size:0.72rem; color:#000000; text-transform:uppercase; letter-spacing:0.03em;">'
        '<div style="flex:0 0 28px;"></div>'
        f'<div style="flex:1; margin-left:0.7rem;">{_html.escape(libelle_colonne)}</div>'
        f'<div>Valeur ({_html.escape(unite) if unite else "native"})</div>'
        '</div>'
    )
    blocs = [entete]
    for l in lignes:
        rang = int(l["rang"])
        titre, valeur = l["titre"], l["valeur"]
        sous_titre = l.get("sous_titre")
        highlight = bool(l.get("highlight", False))

        bg_badge, fg_badge = _COULEURS_MEDAILLE.get(rang, ("#e4e7ec", "#5b6270"))
        fond_ligne = (f"background:{_COULEUR_HIGHLIGHT}14; border-left:3px solid {_COULEUR_HIGHLIGHT};"
                      if highlight else "border-left:3px solid transparent;")
        poids = "700" if highlight else "400"
        titre_affiche = (f"{_ICONE_HIGHLIGHT} " if highlight else "") + _html.escape(str(titre))
        valeur_fmt = f"{valeur:,.{decimales}f}".replace(",", "\u202f")

        bloc_titre = f'<div style="font-weight:{poids};">{titre_affiche}</div>'
        if sous_titre:
            bloc_titre += (f'<div style="font-size:0.72rem; color:#000000; margin-top:0.05rem;">'
                           f'{_html.escape(str(sous_titre))}</div>')

        blocs.append(
            '<div style="display:flex; align-items:center; padding:0.4rem 0.6rem; '
            f'{fond_ligne} border-radius:0.3rem;">'
            f'<div style="flex:0 0 28px; height:28px; border-radius:50%; background:{bg_badge}; '
            f'color:{fg_badge}; display:flex; align-items:center; justify-content:center; '
            f'font-size:0.78rem; font-weight:700; flex-shrink:0; align-self:flex-start; margin-top:0.1rem;">{rang}</div>'
            f'<div style="flex:1; margin-left:0.7rem;">{bloc_titre}</div>'
            f'<div style="font-variant-numeric:tabular-nums; font-weight:{poids}; white-space:nowrap;">{valeur_fmt}</div>'
            '</div>'
        )
    return '<div style="display:flex; flex-direction:column; gap:0.15rem;">' + "".join(blocs) + "</div>"


def _afficher_bloc_flux(flux_val: str, prefixe: str, df_affiche: pd.DataFrame,
                         df_detail: pd.DataFrame, df_top10: pd.DataFrame, unite: str,
                         annees_selectionnees: list[int], noms_geo: dict,
                         devise_resultat: str, noms_produits: dict) -> None:
    """Affiche les 4 sous-onglets (Résumé/Détail/Tendance/Données) pour UN
    SEUL sens de flux (DE=Fournisseur ou TI=Client) -- appelée une fois par
    onglet de haut niveau, sur les mêmes df_affiche/df_detail/df_top10
    filtrés."""
    df_flux = df_affiche[df_affiche["flux"] == flux_val] if not df_affiche.empty else df_affiche
    df_detail_flux = df_detail[df_detail["flux"] == flux_val] if not df_detail.empty else df_detail
    df_top10_flux = df_top10[df_top10["flux"] == flux_val] if not df_top10.empty else df_top10

    if df_flux.empty:
        st.info("Aucun résultat pour ce sens de flux — vérifie qu'il est coché "
                 "dans la barre latérale.")
        return

    onglet_resume, onglet_detail, onglet_proportions, onglet_donnees = st.tabs(
        ["📋 Top 25", "🔍 Détail par produit", "🥧 Proportions", "📄 Données complètes"]
    )

    # ── ONGLET RÉSUMÉ ──────────────────────────────────────────────────────
    with onglet_resume:
        stats = resume_stats(df_detail_flux)
        st.subheader(f"{stats['nb_produits']} produit(s) analysé(s)")

        # Total flux Québec SEUL, pleine largeur, rien à côté -- pour être
        # certain que le montant ne soit jamais tronqué/"cropped".
        st.metric("💰 Total flux Québec", f"{stats['total_flux']:,.0f} {unite}")

        with st.container(key=f"rc_stats_rang_{prefixe}", border=True):
            c1, c2, c3 = st.columns(3)
            c1.metric("🥇 Rang 1", f"{stats['rang1']} / {stats['nb_total']}")
            c2.metric("🎯 Rang ≤ 3", f"{stats['rang3']} / {stats['nb_total']}")
            c3.metric("📊 Rang moyen", stats["rang_moyen"] if stats["rang_moyen"] is not None else "N/D")

        # Top 25 produits -- même UI liste que le top 10 par produit (badge
        # de rang, ⚜️ bleu sur les produits où le Québec est #1), à la place
        # de l'ancien tableau dataframe. Triés par rang_qc (comme avant),
        # pas par valeur -- un produit où QC est #1 ressort en premier.
        with st.container(key=f"rc_top25_{prefixe}", border=True):
            if df_detail_flux.empty:
                st.info("Aucun résultat à détailler.")
            else:
                df_tri = df_detail_flux.sort_values("rang_qc").copy()
                df_tri["Partenaire"] = df_tri["partenaire"].map(lambda c: noms_geo.get(c, c))
                plusieurs_partenaires_resume = df_tri["Partenaire"].nunique() > 1

                lignes_top25 = []
                for _, r in df_tri.iterrows():
                    titre = _titre_produit(r["hs6"], noms_produits)
                    if plusieurs_partenaires_resume:
                        titre += f" · {r['Partenaire']}"
                    sous_titre = (f"1er : {r['top_nom']} ({r['top_valeur']:,.0f} {unite}) "
                                  f"· {r['nb_total']} au total")
                    lignes_top25.append({
                        "rang": r["rang_qc"], "titre": titre, "valeur": r["valeur_qc"],
                        "sous_titre": sous_titre, "highlight": r["rang_qc"] == 1,
                    })
                st.markdown(
                    _html_leaderboard(lignes_top25, unite, "Produit"), unsafe_allow_html=True
                )

                st.caption("Format du fichier téléchargé à finaliser — export brut pour l'instant.")
                col_dl1, col_dl2, _ = st.columns([1, 1, 2])
                with col_dl1:
                    st.download_button(
                        "📥 Top 25 produits — Excel",
                        data=exporter_excel({"Top produits": df_tri}, devise_resultat),
                        file_name=f"rang_commercial_top_produits_{prefixe}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        width='stretch', key=f"rc_dl_top25_xlsx_{prefixe}",
                    )
                with col_dl2:
                    st.download_button(
                        "📥 Top 25 produits — CSV",
                        data=exporter_csv(df_tri),
                        file_name=f"rang_commercial_top_produits_{prefixe}.csv", mime="text/csv",
                        width='stretch', key=f"rc_dl_top25_csv_{prefixe}",
                    )

    # ── ONGLET DÉTAIL PAR PRODUIT (top 10 empilés, un container par SH4) ────
    with onglet_detail:
        if df_top10_flux.empty:
            st.info("Aucun résultat à détailler.")
        else:
            groupes = df_top10_flux[["partenaire", "hs6", "annee"]].drop_duplicates()
            plusieurs_partenaires = groupes["partenaire"].nunique() > 1
            plusieurs_annees = groupes["annee"].nunique() > 1
            # Ordre croissant de code SH4 (ex : 1201, 1345, 3452...).
            groupes = groupes.sort_values(["hs6", "annee", "partenaire"])

            st.caption(f"{len(groupes)} produit(s) — top {min(10, int(df_top10_flux['rang'].max()))} "
                       "fournisseurs/clients par produit, Québec ⚜️ mis en évidence.")

            col_dl1, col_dl2, _ = st.columns([1, 1, 2])
            df_top10_export = df_top10_flux.copy()
            df_top10_export["Partenaire"] = df_top10_export["partenaire"].map(lambda c: noms_geo.get(c, c))
            with col_dl1:
                st.download_button(
                    "📥 Top 10 par produit — Excel",
                    data=exporter_excel({"Top 10 par produit": df_top10_export}, devise_resultat),
                    file_name=f"rang_commercial_top10_par_produit_{prefixe}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    width='stretch', key=f"rc_dl_top10_xlsx_{prefixe}",
                )
            with col_dl2:
                st.download_button(
                    "📥 Top 10 par produit — CSV",
                    data=exporter_csv(df_top10_export),
                    file_name=f"rang_commercial_top10_par_produit_{prefixe}.csv", mime="text/csv",
                    width='stretch', key=f"rc_dl_top10_csv_{prefixe}",
                )
            st.caption("Format du fichier téléchargé à finaliser — export brut pour l'instant.")

            for _, g in groupes.iterrows():
                sous = df_top10_flux[
                    (df_top10_flux["partenaire"] == g["partenaire"]) &
                    (df_top10_flux["hs6"] == g["hs6"]) &
                    (df_top10_flux["annee"] == g["annee"])
                ].sort_values("rang")

                titre = [_titre_produit(g["hs6"], noms_produits)]
                if plusieurs_partenaires:
                    titre.append(noms_geo.get(g["partenaire"], g["partenaire"]))
                if plusieurs_annees:
                    titre.append(str(g["annee"]))

                lignes_top10 = [
                    {"rang": r["rang"], "titre": r["nom"], "valeur": r["valeur"], "highlight": r["est_qc"]}
                    for _, r in sous.iterrows()
                ]

                cle_container = f"rc_top10_{prefixe}_{g['hs6']}_{g['partenaire']}_{g['annee']}"
                with st.container(key=cle_container, border=True):
                    st.markdown(f"**{' · '.join(titre)}**")
                    st.markdown(
                        _html_leaderboard(lignes_top10, unite, "Fournisseur / Client"),
                        unsafe_allow_html=True,
                    )

    # ── ONGLET PROPORTIONS (pie chart, remplace Tendance -- une seule année
    # sélectionnable maintenant, un graphique d'évolution n'a plus de sens) ─
    with onglet_proportions:
        if df_detail_flux.empty:
            st.info("Aucun résultat à afficher.")
        else:
            import plotly.express as px

            df_pie = df_detail_flux.copy()
            df_pie["Produit"] = "SH4 " + df_pie["hs6"].astype(str)
            fig = px.pie(
                df_pie, values="valeur_qc", names="Produit",
                title="Proportion de chaque produit dans le flux Québec (Top 25)",
            )
            fig.update_traces(textposition="inside", textinfo="percent+label")
            st.plotly_chart(fig, width='stretch', key=f"rc_pie_{prefixe}")

    # ── ONGLET DONNÉES COMPLÈTES ───────────────────────────────────────────
    with onglet_donnees:
        df_lisible = df_flux.copy()
        df_lisible["Province"] = df_lisible["province"].map(lambda c: noms_geo.get(c, c))
        df_lisible["Partenaire"] = df_lisible["partenaire"].map(lambda c: noms_geo.get(c, c))
        colonnes_affichage = ["annee", "Province", "Partenaire", "hs6", "valeur",
                               "Rang_vs_provinces", "Nb_provinces",
                               "Rang_vs_tous_fournisseurs", "Nb_fournisseurs_total"]
        colonnes_affichage = [c for c in colonnes_affichage if c in df_lisible.columns]

        st.caption(f"{len(df_lisible):,} ligne(s) — inclut chaque province individuellement, "
                   "pas seulement le Québec (pour audit/export).")
        st.dataframe(df_lisible[colonnes_affichage], width='stretch', height=420)

        col1, col2, _ = st.columns([1, 1, 2])
        with col1:
            st.download_button(
                "📥 Excel", data=exporter_excel({"Rang commercial": df_lisible[colonnes_affichage]}, devise_resultat),
                file_name=f"rang_commercial_qc_etats_{prefixe}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                width='stretch', key=f"rc_dl_xlsx_{prefixe}",
            )
        with col2:
            st.download_button(
                "📥 CSV", data=exporter_csv(df_lisible[colonnes_affichage]),
                file_name=f"rang_commercial_qc_etats_{prefixe}.csv", mime="text/csv",
                width='stretch', key=f"rc_dl_csv_{prefixe}",
            )

with st.sidebar:
    with st.container(border=True):
        st.markdown("**Mode**")
        mode = st.radio(
            "Mode", options=["Sélection personnalisée", "Preset Top25"],
            label_visibility="collapsed", key="rc_mode",
        )

    annee_min_dispo, annee_max_dispo = d.lister_annees_disponibles("CIMT")
    annees_disponibles = list(range(annee_max_dispo, annee_min_dispo - 1, -1))  # plus récente d'abord

    with st.container(border=True):
        st.markdown("**Flux et période**")
        annee_choisie = st.selectbox(
            "Année", options=annees_disponibles, index=0, key="rc_annee",
        )
        annees_selectionnees = [annee_choisie]

        if mode == "Sélection personnalisée":
            flux_cochees = st.multiselect(
                "Flux", options=["DE", "TI"], default=["DE", "TI"], key="rc_flux",
                help="**DE (Fournisseur)** : QC/provinces (production réelle, CIMT/ISQ) "
                     "vs pays étrangers (Census, pays d'origine réelle) -- bases "
                     "cohérentes des deux côtés, aucun biais connu.\n\n"
                     "**TI (Client)** ⚠️ : QC/provinces (CIMT, importations totales) vs "
                     "exportations de l'état (Census, méthode *Origin of Movement* -- "
                     "attribuées à l'état d'où le bien a commencé son parcours "
                     "d'exportation, souvent un port, PAS nécessairement l'état "
                     "producteur). Un état enclavé sans grand port peut être "
                     "sous-représenté, un état-port sur-représenté -- biais documenté "
                     "par le Census Bureau lui-même (~5 % de la valeur d'exportation "
                     "non attribuable à un état). Non corrigeable avec les données "
                     "disponibles -- à garder en tête pour l'interprétation du côté "
                     "Client seulement.",
            )
        else:
            st.caption("DE et TI sont calculés automatiquement en mode Top25 "
                       "(les codes SH4 sont déterminés séparément en TE et TI).",
                       help="**DE (Fournisseur)** : QC/provinces (production réelle, "
                            "CIMT/ISQ) vs pays étrangers (Census, pays d'origine réelle) "
                            "-- bases cohérentes des deux côtés, aucun biais connu.\n\n"
                            "**TI (Client)** ⚠️ : QC/provinces (CIMT, importations "
                            "totales) vs exportations de l'état (Census, méthode "
                            "*Origin of Movement* -- attribuées à l'état d'où le bien a "
                            "commencé son parcours d'exportation, souvent un port, PAS "
                            "nécessairement l'état producteur). Un état enclavé sans "
                            "grand port peut être sous-représenté, un état-port "
                            "sur-représenté -- biais documenté par le Census Bureau "
                            "lui-même (~5 % de la valeur d'exportation non attribuable "
                            "à un état). Non corrigeable avec les données disponibles "
                            "-- à garder en tête pour l'interprétation du côté Client "
                            "seulement.")
            flux_cochees = ["DE", "TI"]

    with st.container(border=True):
        st.markdown("**État(s) américain(s)**")
        entites_etats = [
            (c, t) for c, t in d.lister_entites_cote("CIMT", "b") if t == "ETAT_US"
        ]
        noms_geo = d.referentiel_geo()
        options_etats = sorted([noms_geo.get(c, c) for c, _ in entites_etats])
        libelle_vers_code = {noms_geo.get(c, c): c for c, _ in entites_etats}

        choix_etats = st.multiselect(
            "État(s) visé(s)", options=options_etats, key="rc_etats_multi",
            help="Sélectionner PLUSIEURS états les traite comme un seul "
                 "GROUPE fusionné (ex. Maine + Vermont) -- les échanges "
                 "avec chacun sont additionnés d'abord, puis toute "
                 "l'analyse (rang, top produits) porte sur ce total combiné "
                 "-- pas une comparaison côte à côte des états individuels. "
                 "Le groupe existe pour cette session seulement.",
        )
        etats_selectionnes = [libelle_vers_code[c] for c in choix_etats]
        nom_groupe_etats = " + ".join(choix_etats) if len(etats_selectionnes) > 1 else None
        if nom_groupe_etats:
            st.caption(f"🔗 Groupe : **{nom_groupe_etats}** (fusionné, session seulement)")

    codes_sh4_selectionnes = None
    if mode == "Sélection personnalisée":
        with st.container(border=True):
            st.markdown("**Produits (SH4)**")
            codes_par_niveau = d.codes_hs_par_niveau("CIMT")
            cle_sh2, cle_sh4 = "rc_hs2", "rc_hs4"
            deja_sh4 = st.session_state.get(cle_sh4, [])
            options_sh4 = codes_par_niveau[4] + [c for c in deja_sh4 if c not in codes_par_niveau[4]]
            choix_sh2 = st.multiselect("SH2 (chapitre — inclut tout le SH4 en dessous)",
                                        options=codes_par_niveau[2], key=cle_sh2)
            choix_sh4 = st.multiselect("SH4 (position)", options=options_sh4, key=cle_sh4)
            codes_sh4_selectionnes = sorted(set(choix_sh2) | set(choix_sh4)) or None
            st.caption("Au moins un code SH2 ou SH4 requis — pas d'option "
                       "« tous les produits » pour cet outil.")

    # Devise d'affichage -- lue depuis le sélecteur GLOBAL (sidebar, app.py),
    # pas un container local dupliqué ici. USD/CAD seulement (déjà le cas
    # côté global aussi) -- cet outil compare le Québec à des provinces
    # (CIMT/ISQ, natif CAD) ET à des pays étrangers (Census, natif USD)
    # dans le MÊME classement ; comparer sans harmoniser la devise n'aurait
    # aucun sens, donc "Native" n'est de toute façon plus une option nulle part.
    devise_rc = st.session_state.get("devise_affichage", "USD")

    lancer = st.button("Extraire", type="primary", width='stretch', key="rc_extraire")

cle_session = "rc_resultat"

if lancer:
    erreurs = []
    if not etats_selectionnes:
        erreurs.append("Choisis au moins un état américain.")
    if mode == "Sélection personnalisée" and not codes_sh4_selectionnes:
        erreurs.append("Choisis au moins un code SH2 ou SH4.")
    if mode == "Sélection personnalisée" and not flux_cochees:
        erreurs.append("Coche au moins un flux.")

    if erreurs:
        for e in erreurs:
            st.warning(e)
    else:
        with st.status("Extraction en cours...", expanded=True) as statut:
            nom_cible = nom_groupe_etats or noms_geo.get(etats_selectionnes[0], etats_selectionnes[0])
            if mode == "Preset Top25":
                st.write(f"Détermination des 25 codes SH4 les plus importants pour "
                         f"{nom_cible} (ISQ, séparément Fournisseur/DE et Client/TI)...")
                codes_par_flux = top25_sh4_isq(annees_selectionnees, etats_selectionnes)
                st.write(f"Fournisseur (DE) : {len(codes_par_flux['DE'])} codes retenus : "
                         f"{', '.join(codes_par_flux['DE']) or '—'}")
                st.write(f"Client (TI) : {len(codes_par_flux['TI'])} codes retenus : "
                         f"{', '.join(codes_par_flux['TI']) or '—'}")
                flux_a_extraire = {"DE": codes_par_flux["DE"], "TI": codes_par_flux["TI"]}
            else:
                flux_a_extraire = {f: codes_sh4_selectionnes for f in flux_cochees}

            # Une extraction SÉPARÉE par sens de flux, chacune restreinte à
            # ses propres codes -- jamais les deux flux sur la même liste
            # (voir docstring de top25_sh4_isq pour le bug que ça évite).
            # extraire_et_classer() gère aussi l'harmonisation de devise
            # avant classement, ET la fusion en groupe géographique si
            # nom_groupe_etats est actif (voir son docstring).
            st.write("Ventilation provinciale (CIMT), substitution ISQ, "
                     "fournisseurs étrangers (Census), classement...")
            morceaux_provincial, morceaux_pays = [], []
            for flux_val, codes_flux in flux_a_extraire.items():
                if not codes_flux:
                    continue
                dfp, dfy = extraire_et_classer(
                    annees_selectionnees, flux_val, etats_selectionnes, codes_flux, devise_rc,
                    nom_groupe_etats=nom_groupe_etats,
                )
                morceaux_provincial.append(dfp)
                morceaux_pays.append(dfy)
            df_resultat = (pd.concat(morceaux_provincial, ignore_index=True)
                           if morceaux_provincial else pd.DataFrame())
            df_pays = (pd.concat(morceaux_pays, ignore_index=True)
                       if morceaux_pays else pd.DataFrame())

            st.write("Construction du détail par produit...")
            df_detail = construire_detail_produit(df_resultat, df_pays, noms_geo)
            df_top10 = construire_top10_produit(df_resultat, df_pays, noms_geo)

            # ── VUE D'ENSEMBLE -- indépendante de la sélection Top25/
            # personnalisée en cours, toujours "tous produits" ISQ. Supporte
            # les groupes d'états : sommer d'abord tous les flux identiques
            # (SH6 × année × flux) des états du groupe -- top_produits_isq
            # et classement_commerce_total le font nativement (groupby sans
            # distinguer l'état d'origine) -- puis classer sur ce total.
            # Le RANG parmi les 54 devient N/A pour un groupe (pas
            # comparable un-contre-un à une entité individuelle), mais la
            # part % du marché total US reste calculable et affichée. ────
            st.write("Vue d'ensemble : top 5 tous produits, classement "
                     "inter-états, catégories fixes...")
            etat_ve = etats_selectionnes[0]
            top5 = {
                "DE": top_produits_isq(annees_selectionnees, etats_selectionnes, "DE", devise_rc, 5),
                "TI": top_produits_isq(annees_selectionnees, etats_selectionnes, "TI", devise_rc, 5),
            }
            etats_univers = [c for c, t in d.lister_entites_cote("CIMT", "b") if t == "ETAT_US"]
            classement_total = classement_commerce_total(
                annees_selectionnees, etats_univers, etats_selectionnes, devise_rc
            )

            categories_resultat: dict[str, dict[str, pd.DataFrame]] = {}
            for nom_cat, codes_cat in CATEGORIES_FIXES.items():
                categories_resultat[nom_cat] = {}
                for flux_val in ("DE", "TI"):
                    dfp_cat, dfy_cat = extraire_et_classer(
                        annees_selectionnees, flux_val, etats_selectionnes, codes_cat,
                        devise_rc, nom_groupe_etats=nom_groupe_etats,
                    )
                    df_detail_cat = construire_detail_produit(dfp_cat, dfy_cat, noms_geo)
                    dfp_agg, dfy_agg = agreger_categorie(dfp_cat, dfy_cat, f"Total {nom_cat}")
                    df_res_agg = calculer_rangs(dfp_agg, dfy_agg)
                    df_total_cat = construire_detail_produit(df_res_agg, dfy_agg, noms_geo)
                    categories_resultat[nom_cat][flux_val] = pd.concat(
                        [df_detail_cat, df_total_cat], ignore_index=True
                    )

            # Industrie minière -- détail SH4 complet par stade (filtré par
            # chapitre SH2 via codes_agregation=[]), PLUS un total par stade
            # et un total global -- même mécanisme que les autres catégories
            # fixes (agreger_categorie), réutilisé sur les données déjà
            # extraites pour le détail (pas de nouvelle extraction).
            industrie_miniere_resultat: dict[str, dict[str, pd.DataFrame]] = {}
            industrie_miniere_totaux_stade: dict[str, dict[str, pd.DataFrame]] = {}
            morceaux_mines_dfp = {"DE": [], "TI": []}
            morceaux_mines_dfy = {"DE": [], "TI": []}
            for nom_stade, prefixes_stade in STADES_INDUSTRIE_MINIERE.items():
                industrie_miniere_resultat[nom_stade] = {}
                industrie_miniere_totaux_stade[nom_stade] = {}
                for flux_val in ("DE", "TI"):
                    dfp_stade, dfy_stade = extraire_et_classer(
                        annees_selectionnees, flux_val, etats_selectionnes, prefixes_stade,
                        devise_rc, nom_groupe_etats=nom_groupe_etats, codes_agregation=[],
                    )
                    industrie_miniere_resultat[nom_stade][flux_val] = construire_detail_produit(
                        dfp_stade, dfy_stade, noms_geo
                    )

                    dfp_agg_stade, dfy_agg_stade = agreger_categorie(
                        dfp_stade, dfy_stade, f"Total {nom_stade}"
                    )
                    df_res_agg_stade = calculer_rangs(dfp_agg_stade, dfy_agg_stade)
                    industrie_miniere_totaux_stade[nom_stade][flux_val] = construire_detail_produit(
                        df_res_agg_stade, dfy_agg_stade, noms_geo
                    )

                    morceaux_mines_dfp[flux_val].append(dfp_stade)
                    if not dfy_stade.empty:
                        morceaux_mines_dfy[flux_val].append(dfy_stade)

            industrie_miniere_total: dict[str, pd.DataFrame] = {}
            for flux_val in ("DE", "TI"):
                dfp_mines = (pd.concat(morceaux_mines_dfp[flux_val], ignore_index=True)
                             if morceaux_mines_dfp[flux_val] else pd.DataFrame())
                dfy_mines = (pd.concat(morceaux_mines_dfy[flux_val], ignore_index=True)
                             if morceaux_mines_dfy[flux_val] else pd.DataFrame())
                dfp_agg_tot, dfy_agg_tot = agreger_categorie(dfp_mines, dfy_mines, "Total industrie minière")
                df_res_agg_tot = calculer_rangs(dfp_agg_tot, dfy_agg_tot)
                industrie_miniere_total[flux_val] = construire_detail_produit(
                    df_res_agg_tot, dfy_agg_tot, noms_geo
                )

            statut.update(label="Extraction terminée", state="complete")

        st.session_state[cle_session] = df_resultat
        st.session_state["rc_df_detail"] = df_detail
        st.session_state["rc_df_top10"] = df_top10
        st.session_state["rc_industrie_miniere"] = industrie_miniere_resultat
        st.session_state["rc_industrie_miniere_totaux_stade"] = industrie_miniere_totaux_stade
        st.session_state["rc_industrie_miniere_total"] = industrie_miniere_total
        st.session_state["rc_top5"] = top5
        st.session_state["rc_classement_total"] = classement_total
        st.session_state["rc_categories"] = categories_resultat
        st.session_state["rc_etat_ve"] = etat_ve
        st.session_state["rc_nom_groupe_etats"] = nom_groupe_etats
        # Gèle la devise utilisée POUR CETTE EXTRACTION -- ne doit plus
        # bouger tant qu'une nouvelle extraction n'est pas lancée, même si
        # le widget "rc_devise" change entre-temps (voir usage de
        # devise_resultat, pas devise_rc, dans tout l'affichage ci-dessous).
        st.session_state["rc_devise_resultat"] = devise_rc

df_affiche = st.session_state.get(cle_session, pd.DataFrame())
df_detail = st.session_state.get("rc_df_detail", pd.DataFrame())
df_top10 = st.session_state.get("rc_df_top10", pd.DataFrame())
top5 = st.session_state.get("rc_top5", {})
classement_total = st.session_state.get("rc_classement_total", {})
categories_resultat = st.session_state.get("rc_categories", {})
industrie_miniere_resultat = st.session_state.get("rc_industrie_miniere", {})
industrie_miniere_totaux_stade = st.session_state.get("rc_industrie_miniere_totaux_stade", {})
industrie_miniere_total = st.session_state.get("rc_industrie_miniere_total", {})
etat_ve = st.session_state.get("rc_etat_ve")
nom_groupe_etats_actif = st.session_state.get("rc_nom_groupe_etats")
devise_resultat = st.session_state.get("rc_devise_resultat", "USD")


def _afficher_vue_ensemble(top5: dict, classement_total: dict, categories_resultat: dict,
                            etat_ve: str, unite: str, noms_geo: dict,
                            nom_groupe_etats_actif: str | None = None,
                            noms_produits: dict | None = None,
                            industrie_miniere_resultat: dict | None = None,
                            industrie_miniere_totaux_stade: dict | None = None,
                            industrie_miniere_total: dict | None = None) -> None:
    """Vue d'ensemble -- indépendante de la sélection Top25/personnalisée en
    cours, toujours 'tous produits' (ISQ). Supporte les groupes d'états
    (nom_groupe_etats_actif) : top5/classement/catégories portent alors sur
    le total combiné des états du groupe -- le rang parmi les 54
    juridictions devient N/A (non comparable un-contre-un), mais la part %
    du marché total US reste affichée. Top 5 export/import + commerce
    total TOUJOURS affichés ensemble (pas scindés Fournisseur/Client) ;
    seules les catégories fixes changent de sens, via leurs propres
    sous-onglets."""
    noms_produits = noms_produits or {}
    industrie_miniere_resultat = industrie_miniere_resultat or {}
    industrie_miniere_totaux_stade = industrie_miniere_totaux_stade or {}
    industrie_miniere_total = industrie_miniere_total or {}
    if not top5 or not classement_total:
        st.info("Configure tes filtres dans la barre latérale, puis clique **Extraire**.")
        return

    nom_etat = nom_groupe_etats_actif or noms_geo.get(etat_ve, etat_ve)
    st.subheader(f"Commerce Québec ↔ {nom_etat} — tous produits")

    col_exp, col_imp = st.columns(2)
    for col, cle_flux, titre_bloc, cle_container in [
        (col_exp, "DE", "🚚 Top 5 exportés QC → état", "rc_ve_top5_de"),
        (col_imp, "TI", "🛒 Top 5 importés QC ← état", "rc_ve_top5_ti"),
    ]:
        with col:
            with st.container(key=cle_container, border=True):
                st.markdown(f"**{titre_bloc}**")
                df5 = top5.get(cle_flux)
                if df5 is None or df5.empty:
                    st.info("Aucune donnée.")
                else:
                    lignes5 = [
                        {"rang": i + 1, "titre": _titre_produit(r.hs6, noms_produits), "valeur": r.valeur / 1e6}
                        for i, r in enumerate(df5.itertuples())
                    ]
                    st.markdown(
                        _html_leaderboard(lignes5, f"M$ {unite}", "Produit", decimales=1),
                        unsafe_allow_html=True,
                    )

    with st.container(key="rc_ve_total", border=True):
        st.markdown(f"**Commerce total avec {nom_etat}**")
        st.caption(
            "ℹ️ Méthodologie", help="Tous produits, parmi les 54 juridictions "
            "américaines (50 états + D.C. + Porto Rico + Îles Vierges + "
            "Autres États non identifiés).",
        )
        c1, c2, c3 = st.columns(3)
        for col, cle_flux, label in [
            (c1, "DE", "Exportations QC → état"), (c2, "TI", "Importations QC ← état"),
            (c3, "TOTAL", "Commerce bilatéral total"),
        ]:
            info = classement_total.get(cle_flux, {})
            with col:
                st.metric(label, f"{info.get('valeur', 0) / 1e9:,.2f} G$ {unite}")
                rang, nb_total = info.get("rang"), info.get("nb_total", 54)
                libelle_rang = f"Rang #{rang}/{nb_total}" if rang is not None else "Rang N/A (groupe)"
                st.markdown(
                    f'<span style="font-size:0.8rem; color:#000000;">'
                    f'{libelle_rang} · {info.get("part_pct", 0):.2f} % du total US</span>',
                    unsafe_allow_html=True,
                )

    st.divider()
    st.markdown("### Catégories fixes")
    st.caption("Seule section de cette page qui change de sens selon l'onglet choisi.")
    onglet_fourn_cat, onglet_client_cat = st.tabs(["🚚 Fournisseur", "🛒 Client"])
    for onglet_cat, flux_val in [(onglet_fourn_cat, "DE"), (onglet_client_cat, "TI")]:
        with onglet_cat:
            # Industrie minière -- premier bloc. Total global visible
            # directement (comme les autres catégories fixes), puis 3
            # sous-expanders (un par stade), chacun avec SON total en
            # première ligne suivi du détail SH4 complet.
            with st.container(key=f"rc_ve_mines_{flux_val}", border=True):
                st.markdown("**Industrie minière**")

                def _ligne_mines(r: pd.Series, est_total: bool) -> dict:
                    titre = r["hs6"] if est_total else _titre_produit(r["hs6"], noms_produits)
                    sous_titre = (f"1er : {r['top_nom']} ({r['top_valeur']:,.0f} {unite}) "
                                  f"· {r['nb_total']} au total")
                    return {
                        "rang": r["rang_qc"], "titre": titre, "valeur": r["valeur_qc"],
                        "sous_titre": sous_titre, "highlight": r["rang_qc"] == 1,
                    }

                df_total_global = industrie_miniere_total.get(flux_val, pd.DataFrame())
                if df_total_global.empty:
                    st.info("Aucun total calculable.")
                else:
                    lignes_total_global = [_ligne_mines(r, True) for _, r in df_total_global.iterrows()]
                    st.markdown(
                        _html_leaderboard(lignes_total_global, unite, "Catégorie"), unsafe_allow_html=True
                    )

                for nom_stade, prefixes_stade in STADES_INDUSTRIE_MINIERE.items():
                    df_stade = industrie_miniere_resultat.get(nom_stade, {}).get(flux_val, pd.DataFrame())
                    df_total_stade = industrie_miniere_totaux_stade.get(nom_stade, {}).get(flux_val, pd.DataFrame())
                    with st.expander(f"🔍 {nom_stade}"):
                        if df_stade.empty and df_total_stade.empty:
                            st.info("Aucun résultat.")
                            continue
                        lignes_stade = []
                        if not df_total_stade.empty:
                            lignes_stade += [_ligne_mines(r, True) for _, r in df_total_stade.iterrows()]
                        if not df_stade.empty:
                            df_stade_triee = df_stade.sort_values("rang_qc")
                            lignes_stade += [_ligne_mines(r, False) for _, r in df_stade_triee.iterrows()]
                        st.markdown(
                            _html_leaderboard(lignes_stade, unite, "Produit"), unsafe_allow_html=True
                        )

            for nom_cat in CATEGORIES_FIXES:
                df_cat = categories_resultat.get(nom_cat, {}).get(flux_val, pd.DataFrame())
                with st.container(key=f"rc_ve_cat_{nom_cat}_{flux_val}", border=True):
                    st.markdown(f"**{nom_cat}**")
                    if df_cat.empty:
                        st.info("Aucun résultat.")
                        continue
                    est_total_mask = df_cat["hs6"].astype(str).str.startswith("Total ")
                    df_codes = df_cat[~est_total_mask].sort_values("rang_qc")
                    df_total_ligne = df_cat[est_total_mask]

                    def _ligne_leaderboard(r: pd.Series, est_total: bool) -> dict:
                        titre = r["hs6"] if est_total else _titre_produit(r["hs6"], noms_produits)
                        sous_titre = (f"1er : {r['top_nom']} ({r['top_valeur']:,.0f} {unite}) "
                                      f"· {r['nb_total']} au total")
                        return {
                            "rang": r["rang_qc"], "titre": titre, "valeur": r["valeur_qc"],
                            "sous_titre": sous_titre,
                            # Highlight uniquement si le Québec est #1 -- pas
                            # un traitement spécial pour la ligne Total (bug
                            # corrigé : elle ressortait en bleu même quand le
                            # Québec n'était pas premier, ex. Finlande #1).
                            "highlight": r["rang_qc"] == 1,
                        }

                    if df_total_ligne.empty:
                        st.info("Aucun total calculable.")
                    else:
                        lignes_total = [_ligne_leaderboard(r, True) for _, r in df_total_ligne.iterrows()]
                        st.markdown(
                            _html_leaderboard(lignes_total, unite, "Catégorie"), unsafe_allow_html=True
                        )

                    if not df_codes.empty:
                        with st.expander("🔍 Détail par produit"):
                            lignes_detail = [_ligne_leaderboard(r, False) for _, r in df_codes.iterrows()]
                            st.markdown(
                                _html_leaderboard(lignes_detail, unite, "Produit"),
                                unsafe_allow_html=True,
                            )


if df_affiche.empty:
    st.info("Configure tes filtres dans la barre latérale, puis clique **Extraire**.")
else:
    noms_geo = d.referentiel_geo()
    noms_produits = d.referentiel_produits()
    unite = devise_resultat

    onglet_fournisseur, onglet_client, onglet_vue_ensemble = st.tabs([
        "🚚 Fournisseur — le Québec vend à l'état (DE)",
        "🛒 Client — le Québec achète de l'état (TI)",
        "📊 Vue d'ensemble",
    ])

    with onglet_fournisseur:
        _afficher_bloc_flux("DE", "de", df_affiche, df_detail, df_top10, unite,
                             annees_selectionnees, noms_geo, devise_resultat, noms_produits)
    with onglet_client:
        _afficher_bloc_flux("TI", "ti", df_affiche, df_detail, df_top10, unite,
                             annees_selectionnees, noms_geo, devise_resultat, noms_produits)
    with onglet_vue_ensemble:
        _afficher_vue_ensemble(top5, classement_total, categories_resultat,
                                etat_ve, unite, noms_geo, nom_groupe_etats_actif, noms_produits,
                                industrie_miniere_resultat, industrie_miniere_totaux_stade,
                                industrie_miniere_total)