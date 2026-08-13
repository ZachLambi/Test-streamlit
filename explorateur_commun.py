"""
explorateur_commun.py — Logique partagée de l'explorateur de données
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Extrait de l'ancien app.py monolithique lors du passage à une structure
multi-pages (st.Page / st.navigation) — voir app.py pour le routeur.

Deux modèles d'interface, réutilisés par chaque page pages/explorateur_*.py :
- afficher_onglet_directionnel(source) : ISQ/CIMT/Census — côté A
  (domestique) + côté B (partenaire).
- afficher_onglet_symetrique(source) : BACI — pays-à-pays, deux sélecteurs
  indépendants.

CHANGEMENTS UI (14 juillet 2026, vs l'ancien app.py à onglet unique) :
- Filtres déplacés de la colonne de gauche (st.columns([1, 2.2])) vers
  st.sidebar — les résultats récupèrent toute la largeur principale au
  lieu de ~69%. Cohabite bien avec le widget de navigation (nav en haut
  de la sidebar, filtres en dessous, par page).
- Section "Métriques" en section normale (comme Flux/Géographie/Produits),
  pas un expander repliable — cohérence visuelle demandée : toutes les
  sections de filtres ont le même traitement, pas de comportement
  spécial pour celle-ci.
- Ligne de résumé compacte juste au-dessus du bouton Extraire, pour voir
  d'un coup d'œil la sélection active sans remonter dans chaque section
  (plus utile maintenant que les filtres sont dans la sidebar, donc moins
  visibles en permanence que l'ancienne disposition à deux colonnes).
"""

import streamlit as st
import pandas as pd

from donnees import (
    extraire, regrouper, appliquer_metriques_avec_recul, METRIQUES_DISPONIBLES, UNITE_PAR_SOURCE,
    SOURCES_PARQUET, NIVEAUX_SOURCES, MODE_TEST,
    lister_flux_disponibles, lister_entites_cote, lister_annees_disponibles, codes_hs_par_niveau,
    referentiel_geo, REFERENTIEL_GEO_DISPONIBLE, source_symetrique,
    CATEGORIE_PAYS, CATEGORIE_ETATS,
    convertir_devise, libelle_unite,
)
from export import exporter_excel, exporter_csv, mettre_en_forme_principal, mettre_en_forme_metrique, formater_pour_ecran

# Libellé de l'agrégat "Total" du côté domestique, par source — CIMT
# explicitement demandé "Total (Canada)"; Census suit le même principe
# pour la cohérence (pas explicitement demandé, facile à retirer si non désiré).
LIBELLE_TOTAL_COTE_A = {"CIMT": "Total (Canada)", "CENSUS": "Total (États-Unis)"}


def _libelle_partenaire(code: str, type_partenaire: str, noms: dict[str, str]) -> str:
    """Nom seul (repli sur le code si le référentiel géo n'a pas d'entrée
    pour ce code) — pas de suffixe code/type dans l'affichage."""
    return noms.get(code, code)


def _trier_par_nom(entites: list[tuple[str, str]], noms_geo: dict[str, str]) -> list[tuple[str, str]]:
    """Trie une liste de (code, type) par NOM affiché, alphabétique — pas
    par code (l'ordre par défaut de lister_entites_cote), qui ne
    correspond à l'alphabet que par coïncidence."""
    return sorted(entites, key=lambda ct: _libelle_partenaire(ct[0], ct[1], noms_geo).casefold())


def _construire_libelles_series(df: pd.DataFrame, noms_geo: dict[str, str]) -> pd.Series:
    """Étiquette lisible par série (une ligne par combinaison flux/origine/
    destination/hs6), pour le sélecteur et la légende du graphique.
    N'inclut Flux et Code HS6 que s'ils VARIENT réellement dans
    l'extraction -- si un seul flux ou qu'aucun produit n'a été précisé,
    le répéter dans chaque étiquette n'ajoute rien et alourdit la lecture."""
    parties = []
    if "origine" in df.columns and "destination" in df.columns:
        noms_o = df["origine"].map(lambda c: noms_geo.get(c, c))
        noms_d = df["destination"].map(lambda c: noms_geo.get(c, c))
        parties.append(noms_o + " → " + noms_d)
    if "flux" in df.columns and df["flux"].nunique() > 1:
        parties.append(df["flux"].astype(str))
    if "hs6" in df.columns and df["hs6"].nunique() > 1:
        parties.append("SH " + df["hs6"].astype(str))

    if not parties:
        return pd.Series(["Total"] * len(df), index=df.index)
    etiquette = parties[0]
    for partie in parties[1:]:
        etiquette = etiquette + " · " + partie
    return etiquette


TOTAL_PRODUITS = "Total (tous les produits)"
_LIBELLES_NIVEAU_HS = {2: "SH2 (chapitre)", 4: "SH4 (position)", 6: "SH6 (sous-position — détail exact)"}


def _ajouter_codes_hs_colles(cles_par_niveau: dict[int, str], cle_texte: str) -> None:
    """Callback du champ 'coller des codes' — route chaque code vers le
    bon menu (SH2/SH4/SH6) selon SA LONGUEUR en chiffres, pas besoin de
    choisir le menu à la main. Un code d'une longueur non reconnue (pas 2,
    4 ou 6 chiffres) est simplement ignoré plutôt que de deviner où le
    mettre."""
    texte = st.session_state.get(cle_texte, "")
    nouveaux = [c.strip() for c in texte.split(",") if c.strip()]
    if not nouveaux:
        return
    for code in nouveaux:
        cle = cles_par_niveau.get(len(code))
        if cle is None:
            continue
        actuel = st.session_state.get(cle, [])
        if code not in actuel:
            st.session_state[cle] = actuel + [code]
    st.session_state[cle_texte] = ""


def _selecteur_codes_hs(source: str) -> tuple[list[str] | None, bool]:
    """Sélecteur de codes HS à trois niveaux — SH2/SH4/SH6, chacun avec sa
    propre liste de codes réellement présents dans les données de cette
    source (dérivés par troncature, pas une nomenclature codée en dur), et
    dont les sélections se COMBINENT (comme Pays/États) plutôt que de
    s'écraser entre elles au changement de niveau.

    'Total (tous les produits)' est une case à cocher séparée, pas une
    entrée dans un des menus — évite l'ambiguïté "dans quel menu la mettre"
    maintenant qu'il y en a trois.

    Un champ de collage unique route chaque code vers le bon niveau selon
    sa longueur (ex: coller '87,8703,271019' remplit SH2, SH4 et SH6 en un
    coup, chacun dans son propre menu).

    Retourne (codes_hs: list[str]|None, agreger_produits: bool)."""
    codes_par_niveau = codes_hs_par_niveau(source)
    cles_par_niveau = {n: f"hs{n}_{source}" for n in (2, 4, 6)}
    cle_texte = f"hs_texte_{source}"

    agreger_produits = st.checkbox(TOTAL_PRODUITS, key=f"hs_total_{source}")

    codes_choisis: list[str] = []
    for niveau in (2, 4, 6):
        cle = cles_par_niveau[niveau]
        deja_selectionnes = st.session_state.get(cle, [])
        options = codes_par_niveau[niveau] + [
            c for c in deja_selectionnes if c not in codes_par_niveau[niveau]
        ]
        choix = st.multiselect(
            _LIBELLES_NIVEAU_HS[niveau], options=options, key=cle,
        )
        codes_choisis += choix

    st.text_input(
        "Ou coller des codes séparés par virgule (Entrée pour ajouter — "
        "routés automatiquement vers SH2/SH4/SH6 selon leur longueur)",
        key=cle_texte,
        on_change=_ajouter_codes_hs_colles, args=(cles_par_niveau, cle_texte),
    )
    st.caption(
        "Vide = détail complet. Sélectionner un SH2/SH4 somme automatiquement "
        "tous les SH6 sous ce préfixe en une seule ligne. Cocher Total en plus "
        "de codes précis ajoute une ligne de somme complète SANS retirer le "
        "détail des codes choisis."
    )

    return (codes_choisis or None), agreger_produits


def _selecteur_cote_a(source: str, entites_a: list[tuple[str, str]], noms_geo: dict[str, str]):
    """Côté domestique. Retourne (codes: list|None, agreger: bool).
    Si une seule valeur est possible pour cette source (ex: ISQ = Québec
    toujours), n'affiche RIEN — pas de sélecteur pour un choix qui n'existe pas.

    'Total (Canada)'/'Total (États-Unis)' est la PREMIÈRE option d'un seul
    menu (pas une case à cocher séparée ni un choix radio exclusif) — se
    combine avec une sélection précise plutôt que de la remplacer, même
    principe que pour les codes HS."""
    if len(entites_a) <= 1:
        return None, False

    libelle_total = LIBELLE_TOTAL_COTE_A.get(source, "Total")
    entites_triees = _trier_par_nom(entites_a, noms_geo)
    options = [libelle_total] + [_libelle_partenaire(c, t, noms_geo) for c, t in entites_triees]
    libelle_vers_code = {_libelle_partenaire(c, t, noms_geo): c for c, t in entites_triees}

    choix = st.multiselect(
        "Domestique", options=options, key=f"cote_a_{source}",
        help=f"'{libelle_total}' somme tout en une ligne. Se combine avec une "
             "sélection précise ci-dessous plutôt que de la remplacer.",
    )
    agreger = libelle_total in choix
    codes = [libelle_vers_code[lbl] for lbl in choix if lbl != libelle_total]
    return (codes or None), agreger


TOTAL_PAYS = "Total (tous les pays)"


def _selecteur_cote_b(source: str, entites_b: list[tuple[str, str]], noms_geo: dict[str, str]):
    """Côté partenaire. Retourne (codes: list|None, agreger: bool).
    Pays et États sont DEUX menus indépendants dont les sélections se
    combinent (pas un choix exclusif) — États absent si la source n'a
    aucun partenaire de type ETAT_US (ex: Census).

    'Total (tous les pays)' est la PREMIÈRE option du menu PAYS uniquement
    — pas une case à cocher séparée, et pas dupliqué dans le menu États :
    pour le total des États-Unis spécifiquement, sélectionner 'États-Unis'
    directement dans le menu Pays suffit déjà (l'agrégat pays existe comme
    entité à part entière)."""
    pays = [(c, t) for c, t in entites_b if t == "PAYS"]
    etats = [(c, t) for c, t in entites_b if t == "ETAT_US"]
    a_des_etats = len(etats) > 0

    pays_tries = _trier_par_nom(pays, noms_geo)
    options_pays = [TOTAL_PAYS] + [_libelle_partenaire(c, t, noms_geo) for c, t in pays_tries]
    libelle_vers_code_pays = {_libelle_partenaire(c, t, noms_geo): c for c, t in pays_tries}

    choix_pays = st.multiselect(
        CATEGORIE_PAYS, options=options_pays, key=f"cote_b_pays_{source}",
        help=f"'{TOTAL_PAYS}' somme tous les pays en une ligne (exclut les "
             "états, déjà comptés dans l'agrégat pays — évite le double "
             "comptage). Se combine avec une sélection précise plutôt que "
             "de la remplacer.",
    )
    agreger = TOTAL_PAYS in choix_pays
    codes_choisis = [libelle_vers_code_pays[lbl] for lbl in choix_pays if lbl != TOTAL_PAYS]

    if a_des_etats:
        etats_tries = _trier_par_nom(etats, noms_geo)
        options_etats = [_libelle_partenaire(c, t, noms_geo) for c, t in etats_tries]
        libelle_vers_code_etats = {_libelle_partenaire(c, t, noms_geo): c for c, t in etats_tries}
        choix_etats = st.multiselect(
            CATEGORIE_ETATS, options=options_etats, key=f"cote_b_etats_{source}",
            help="Vide = tous les états en détail. Se combine avec la "
                 "sélection de pays ci-dessus (pas exclusif). Pour le total "
                 "des États-Unis, sélectionner 'États-Unis' dans Pays plutôt "
                 "que d'agréger les états ici.",
        )
        codes_choisis += [libelle_vers_code_etats[lbl] for lbl in choix_etats]

    return (codes_choisis or None), agreger


def _modes_axe(agreger: bool, valeurs_precises: list[str] | None) -> list[tuple[str, list[str] | None]]:
    """Détermine les 'modes' actifs pour UN axe (produits ou partenaires
    côté B) : 'total' et/ou 'precis' — non exclusifs, comme demandé. Si
    aucun des deux n'est actif, un seul mode 'detail' (aucun filtre =
    détail complet), pour ne jamais retourner une liste vide."""
    modes: list[tuple[str, list[str] | None]] = []
    if agreger:
        modes.append(("total", None))
    if valeurs_precises:
        modes.append(("precis", valeurs_precises))
    if not modes:
        modes.append(("detail", None))
    return modes


def _extraire_combine(
    source: str, annees, flux,
    partenaires_a=None, agreger_a=False,
    partenaires_b=None, agreger_b=False,
    codes_hs=None, agreger_produits=False,
) -> pd.DataFrame:
    """'Total' n'est PAS exclusif sur les TROIS axes qui l'offrent — côté A
    (domestique), côté B (partenaires, Pays uniquement), et produits (HS).
    Si 'Total' est coché EN MÊME TEMPS qu'une sélection précise sur ce même
    axe, les deux apparaissent dans le résultat plutôt que l'un ou l'autre.

    Implémenté comme le PRODUIT CARTÉSIEN des modes actifs de chaque axe
    (voir _modes_axe) — une extraction+regroupement par combinaison, puis
    concaténation. Jusqu'à 2×2×2=8 combinaisons si les trois axes ont
    Total + précis actifs simultanément — en pratique presque toujours
    beaucoup moins, chaque axe inactif ne comptant que pour 1 mode."""
    modes_a = _modes_axe(agreger_a, partenaires_a)
    modes_b = _modes_axe(agreger_b, partenaires_b)
    modes_hs = _modes_axe(agreger_produits, codes_hs)

    morceaux = []
    for type_a, valeurs_a in modes_a:
        for type_b, valeurs_b in modes_b:
            for type_hs, valeurs_hs in modes_hs:
                df = extraire(
                    sources=[source], annees=annees, flux=flux,
                    partenaires_a=(valeurs_a if type_a == "precis" else None),
                    agreger_a=(type_a == "total"),
                    partenaires_b=(valeurs_b if type_b == "precis" else None),
                    hs6_prefixes=(valeurs_hs if type_hs == "precis" else None),
                )
                df = regrouper(
                    df,
                    hs6_prefixes=(valeurs_hs if type_hs == "precis" else None),
                    agreger_produits=(type_hs == "total"),
                    agreger_a=(type_a == "total"),
                    agreger_b=(type_b == "total"),
                )
                morceaux.append(df)

    if not morceaux:
        return pd.DataFrame()
    return pd.concat(morceaux, ignore_index=True) if len(morceaux) > 1 else morceaux[0]


def _section(titre: str):
    """Bloc visuel délimité — bordure arrondie native de Streamlit
    (st.container(border=True)), avec un titre à l'intérieur. Utilisé pour
    regrouper visuellement les filtres par thème (Flux et période,
    Géographie, Produits) dans la barre latérale."""
    conteneur = st.container(border=True)
    conteneur.markdown(f"**{titre}**")
    return conteneur


def _fragment_resume(codes: list[str] | None, agreger: bool, nom_total: str, nom_detail: str) -> str:
    """Fragment de texte court pour la ligne de résumé — décrit l'état
    d'un axe (Total + N précis / Total seul / N précis / détail complet)
    sans reproduire tous les libellés choisis un par un."""
    if agreger and codes:
        return f"{nom_total} + {len(codes)} précis"
    if agreger:
        return nom_total
    if codes:
        return f"{len(codes)} précis"
    return nom_detail


def _afficher_resume_filtres(
    annees_selectionnees: list[int], flux_cochees: list[str],
    frag_a: str | None, frag_b: str, frag_produits: str,
) -> None:
    """Ligne de résumé compacte affichée juste au-dessus du bouton
    Extraire — utile surtout depuis que les filtres sont dans la sidebar
    (moins visibles en permanence que l'ancienne disposition à deux
    colonnes). Un coup d'œil suffit pour confirmer la sélection active
    sans remonter dans chaque section."""
    morceaux = []
    if annees_selectionnees:
        a_min, a_max = min(annees_selectionnees), max(annees_selectionnees)
        morceaux.append(f"{a_min}-{a_max}" if a_min != a_max else str(a_min))
    if flux_cochees:
        morceaux.append("+".join(flux_cochees))
    if frag_a:
        morceaux.append(frag_a)
    morceaux.append(frag_b)
    morceaux.append(frag_produits)
    st.caption(" · ".join(morceaux))


def _devise_choisie() -> str | None:
    """Lit le sélecteur global de devise (app.py) — None si 'Native (par
    source)' ou si le sélecteur n'existe pas encore (première visite d'une
    page avant que app.py n'ait tourné, cas limite). None = pas de
    conversion, comportement d'avant l'ajout de cette fonctionnalité."""
    choix = st.session_state.get("devise_affichage", "Native (par source)")
    return choix if choix in ("CAD", "USD") else None


def afficher_onglet_directionnel(source: str) -> None:
    """ISQ / CIMT / Census — côté A (domestique) + côté B (partenaire).
    Filtres dans la sidebar, résultats en pleine largeur du corps principal."""

    flux_disponibles = lister_flux_disponibles(source)
    entites_a = lister_entites_cote(source, "a")
    entites_b = lister_entites_cote(source, "b")
    annee_min_dispo, annee_max_dispo = lister_annees_disponibles(source)
    noms_geo = referentiel_geo()

    if not flux_disponibles:
        st.error(f"Aucune donnée disponible pour {source}.")
        return

    with st.sidebar:
        with _section("Flux et période"):
            if annee_min_dispo == annee_max_dispo:
                st.caption(f"Année disponible : {annee_min_dispo}")
                annees_selectionnees = [annee_min_dispo]
            else:
                annee_min, annee_max = st.slider(
                    "Années", min_value=annee_min_dispo, max_value=annee_max_dispo,
                    value=(annee_min_dispo, annee_max_dispo),
                    key=f"annees_{source}",
                )
                annees_selectionnees = list(range(annee_min, annee_max + 1))

            flux_cochees = st.multiselect(
                "Flux", options=flux_disponibles, default=flux_disponibles,
                key=f"flux_{source}",
            )

        with _section("Géographie"):
            partenaires_a, agreger_a = _selecteur_cote_a(source, entites_a, noms_geo)
            if len(entites_a) > 1:  # sélecteur "Domestique" réellement affiché ci-dessus
                st.divider()
            partenaires_b, agreger_b = _selecteur_cote_b(source, entites_b, noms_geo)

        with _section("Produits"):
            codes_hs, agreger_produits = _selecteur_codes_hs(source)

        with _section("Métriques"):
            metriques_cochees = [
                cle for cle, (libelle, _) in METRIQUES_DISPONIBLES.items()
                if st.checkbox(libelle, value=(cle == "variation_annuelle"), key=f"metrique_{cle}_{source}")
            ]
            cagr_n_annees = 5
            if "cagr" in metriques_cochees:
                cagr_n_annees = st.number_input(
                    "TCAC sur combien d'années", min_value=2, max_value=15, value=5,
                    key=f"cagr_n_{source}",
                )

        frag_a = None
        if len(entites_a) > 1:
            frag_a = _fragment_resume(
                partenaires_a, agreger_a, LIBELLE_TOTAL_COTE_A.get(source, "Total"),
                "Détail (toutes entités)",
            )
        frag_b = _fragment_resume(partenaires_b, agreger_b, TOTAL_PAYS, "Détail (tous partenaires)")
        frag_produits = _fragment_resume(codes_hs, agreger_produits, TOTAL_PRODUITS, "Détail HS6 complet")
        _afficher_resume_filtres(annees_selectionnees, flux_cochees, frag_a, frag_b, frag_produits)

        lancer = st.button("Extraire", type="primary", width='stretch', key=f"extraire_{source}")

    cle_session = f"resultat_{source}"

    if lancer:
        if not flux_cochees:
            st.warning("Coche au moins un flux.")
        else:
            with st.spinner("Extraction en cours..."):
                # Si la variation annuelle est demandée, va chercher une année
                # de plus avant la plage choisie — juste pour permettre de
                # calculer la variation de la toute première année
                # sélectionnée. Cette année de recul est retirée du résultat
                # final par appliquer_metriques_avec_recul(), et n'influence
                # jamais le CAGR (calculé séparément, sur la vraie plage).
                annee_min_reelle = min(annees_selectionnees)
                annees_extraction = annees_selectionnees
                if "variation_annuelle" in metriques_cochees:
                    annees_extraction = [annee_min_reelle - 1] + annees_selectionnees

                df = _extraire_combine(
                    source, annees_extraction, flux_cochees,
                    partenaires_a=partenaires_a, agreger_a=agreger_a,
                    partenaires_b=partenaires_b, agreger_b=agreger_b,
                    codes_hs=codes_hs, agreger_produits=agreger_produits,
                )
                devise_cible = _devise_choisie()
                if devise_cible:
                    df = convertir_devise(df, devise_cible)
                if metriques_cochees:
                    df = appliquer_metriques_avec_recul(
                        df, metriques_cochees, annee_min_reelle, cagr_n_annees=cagr_n_annees
                    )
            st.session_state[cle_session] = df
            # Gèle la devise utilisée POUR CETTE EXTRACTION -- lue par
            # _afficher_resultats() au lieu du sélecteur global en direct,
            # pour que le libellé affiché ne bouge plus tant qu'une nouvelle
            # extraction n'est pas lancée (voir _devise_gelee()).
            st.session_state[f"{cle_session}_devise"] = devise_cible

    _afficher_resultats(source, cle_session)


def afficher_onglet_symetrique(source: str) -> None:
    """BACI — pays-à-pays, deux sélecteurs indépendants pour choisir une
    paire. Filtres dans la sidebar, résultats en pleine largeur."""

    flux_disponibles = lister_flux_disponibles(source)
    entites = lister_entites_cote(source, "a")  # a == b pour une source symétrique
    annee_min_dispo, annee_max_dispo = lister_annees_disponibles(source)
    noms_geo = referentiel_geo()

    if not flux_disponibles:
        st.error(f"Aucune donnée disponible pour {source}.")
        return

    with st.sidebar:
        with _section("Flux et période"):
            if annee_min_dispo == annee_max_dispo:
                st.caption(f"Année disponible : {annee_min_dispo}")
                annees_selectionnees = [annee_min_dispo]
            else:
                annee_min, annee_max = st.slider(
                    "Années", min_value=annee_min_dispo, max_value=annee_max_dispo,
                    value=(annee_min_dispo, annee_max_dispo),
                    key=f"annees_{source}",
                )
                annees_selectionnees = list(range(annee_min, annee_max + 1))

            flux_cochees = st.multiselect(
                "Flux", options=flux_disponibles, default=flux_disponibles,
                key=f"flux_{source}",
            )

        with _section("Géographie"):
            entites_triees = _trier_par_nom(entites, noms_geo)
            options = [_libelle_partenaire(c, t, noms_geo) for c, t in entites_triees]
            libelle_vers_code = {_libelle_partenaire(c, t, noms_geo): c for c, t in entites_triees}

            choix_1 = st.multiselect(
                "Pays 1", options=options, key=f"pays1_{source}",
                help="Vide = n'importe quel pays de ce côté.",
            )
            choix_2 = st.multiselect(
                "Pays 2", options=options, key=f"pays2_{source}",
                help="Vide = n'importe quel pays de ce côté. Si les deux listes "
                     "sont remplies, seule la paire exacte est retenue (dans les "
                     "deux sens). Si une seule l'est, tout échange impliquant ce "
                     "pays est retenu.",
            )
            partenaires_1 = [libelle_vers_code[lbl] for lbl in choix_1] or None
            partenaires_2 = [libelle_vers_code[lbl] for lbl in choix_2] or None

        with _section("Produits"):
            codes_hs, agreger_produits = _selecteur_codes_hs(source)

        with _section("Métriques"):
            metriques_cochees = [
                cle for cle, (libelle, _) in METRIQUES_DISPONIBLES.items()
                if st.checkbox(libelle, value=(cle == "variation_annuelle"), key=f"metrique_{cle}_{source}")
            ]
            cagr_n_annees = 5
            if "cagr" in metriques_cochees:
                cagr_n_annees = st.number_input(
                    "TCAC sur combien d'années", min_value=2, max_value=15, value=5,
                    key=f"cagr_n_{source}",
                )

        frag_geo = f"{len(choix_1) or 'toutes'} × {len(choix_2) or 'toutes'} entité(s)" \
            if (choix_1 or choix_2) else "Toutes les paires"
        frag_produits = _fragment_resume(codes_hs, agreger_produits, TOTAL_PRODUITS, "Détail HS6 complet")
        _afficher_resume_filtres(annees_selectionnees, flux_cochees, None, frag_geo, frag_produits)

        lancer = st.button("Extraire", type="primary", width='stretch', key=f"extraire_{source}")

    cle_session = f"resultat_{source}"

    if lancer:
        if not flux_cochees:
            st.warning("Coche au moins un flux.")
        else:
            with st.spinner("Extraction en cours..."):
                annee_min_reelle = min(annees_selectionnees)
                annees_extraction = annees_selectionnees
                if "variation_annuelle" in metriques_cochees:
                    annees_extraction = [annee_min_reelle - 1] + annees_selectionnees

                df = _extraire_combine(
                    source, annees_extraction, flux_cochees,
                    partenaires_a=partenaires_1, partenaires_b=partenaires_2,
                    codes_hs=codes_hs, agreger_produits=agreger_produits,
                )
                devise_cible = _devise_choisie()
                if devise_cible:
                    df = convertir_devise(df, devise_cible)
                if metriques_cochees:
                    df = appliquer_metriques_avec_recul(
                        df, metriques_cochees, annee_min_reelle, cagr_n_annees=cagr_n_annees
                    )
            st.session_state[cle_session] = df
            st.session_state[f"{cle_session}_devise"] = devise_cible

    _afficher_resultats(source, cle_session)


def _graphique_ligne_temporelle(df_graph: pd.DataFrame, series_selectionnees: list[str],
                                 mode: str, unite: str, echelle_log: bool = False):
    """Ligne temporelle. `mode` contrôle ce qui est tracé :
      - "valeur"     : Valeur seule, un axe.
      - "variation"  : Variation annuelle seule, un axe.
      - "les_deux"   : Valeur (plein, axe gauche) + Variation (pointillé,
        axe droit) -- MÊME couleur pour les deux traits d'une série (seul
        le style change) ; grille de l'axe droit masquée (showgrid=False)
        pour qu'il n'y ait qu'UN SEUL jeu de lignes horizontales à
        l'écran -- les deux axes ont des unités différentes (devise vs %),
        faire "coïncider" leurs graduations n'aurait été que cosmétique et
        aurait pu laisser croire à une corrélation qui n'existe pas
        forcément ; les masquer sur un des deux axes règle le chevauchement
        sans prétendre à une correspondance entre les échelles.

    hovertemplate explicite sur toutes les traces -- SANS ça, le survol de
    la souris affiche la valeur flottante brute telle que stockée (ex.
    76.42567891...) au lieu d'un nombre arrondi lisible. Log seulement sur
    l'axe Valeur -- la Variation peut être négative, un axe log ne peut
    pas l'afficher (et n'a pas de sens pour un %)."""
    import plotly.graph_objects as go
    import plotly.express as px
    from plotly.subplots import make_subplots

    les_deux = mode == "les_deux"
    fig = make_subplots(specs=[[{"secondary_y": True}]]) if les_deux else go.Figure()
    palette = px.colors.qualitative.Plotly

    for i, serie in enumerate(series_selectionnees):
        couleur = palette[i % len(palette)]
        sous = df_graph[df_graph["_serie"] == serie].sort_values("annee")

        if mode in ("valeur", "les_deux"):
            trace_valeur = go.Scatter(
                x=sous["annee"], y=sous["valeur"], mode="lines+markers",
                name=serie, legendgroup=serie,
                line=dict(color=couleur, dash="solid", width=2),
                hovertemplate=f"{serie}<br>Valeur : %{{y:,.0f}} {unite}<extra></extra>",
            )
            fig.add_trace(trace_valeur, secondary_y=False) if les_deux else fig.add_trace(trace_valeur)

        if mode in ("variation", "les_deux"):
            trace_variation = go.Scatter(
                x=sous["annee"], y=sous["variation_pct"], mode="lines+markers",
                name=serie, legendgroup=serie, showlegend=(mode == "variation"),
                line=dict(color=couleur, dash="dot" if les_deux else "solid",
                          width=1.5 if les_deux else 2),
                marker=dict(size=5),
                hovertemplate=f"{serie} (Variation) : %{{y:.2f}} %<extra></extra>",
            )
            fig.add_trace(trace_variation, secondary_y=True) if les_deux else fig.add_trace(trace_variation)

    fig.update_xaxes(title_text="Année", dtick=1)
    if les_deux:
        fig.update_yaxes(title_text=f"Valeur ({unite})", secondary_y=False, showgrid=True,
                          type="log" if echelle_log else "linear")
        fig.update_yaxes(title_text="Variation annuelle (%)", secondary_y=True, ticksuffix="%",
                          showgrid=False)
    elif mode == "valeur":
        fig.update_yaxes(title_text=f"Valeur ({unite})", type="log" if echelle_log else "linear")
    else:
        fig.update_yaxes(title_text="Variation annuelle (%)", ticksuffix="%")
    fig.update_layout(hovermode="x unified", legend_title_text="Série", margin=dict(t=20, b=0))
    return fig


def _selecteur_dimension(df: pd.DataFrame, colonne: str, libelle: str, source: str,
                          noms: dict[str, str] | None = None) -> list:
    """Multiselect pour UNE dimension (Flux/Origine/Destination/Code SH),
    n'offrant que les valeurs RÉELLEMENT présentes dans l'extraction
    (pas le référentiel complet) -- comme les filtres de la barre
    latérale. Indépendant des autres dimensions (pas de filtrage en
    cascade) -- la liste d'options reste stable peu importe ce qui est
    choisi ailleurs, pour un comportement prévisible."""
    codes = df[colonne].unique().tolist()
    noms = noms or {}
    codes_tries = sorted(codes, key=lambda c: noms.get(c, c).casefold())
    return st.multiselect(
        libelle, options=codes_tries, default=codes_tries,
        format_func=lambda c: noms.get(c, c),
        key=f"graph_{colonne}_{source}",
    )


def _afficher_graphiques(df: pd.DataFrame, noms_geo: dict[str, str], avec_variation: bool,
                          unite: str, source: str) -> None:
    """Onglet Graphiques : un menu déroulant par dimension qui varie dans
    l'extraction, pour isoler rapidement un sous-ensemble (ex: toutes les
    exportations d'un pays) -- plus simple qu'une liste plate de toutes
    les combinaisons à cocher une par une.

    Sources SYMÉTRIQUES (BACI) : Origine/Destination brutes = "Pays 1" /
    "Pays 2", sans transformation -- aucun des deux côtés n'a de sens fixe.

    Sources DIRECTIONNELLES (ISQ/CIMT/Census) : PAS Origine/Destination
    brutes -- ces colonnes s'INVERSENT selon le flux (DE/TE : origine =
    domestique ; TI : destination = domestique, voir extraire() dans
    donnees.py). Un seul menu "Origine" mélangerait donc provinces/Québec
    ET pays partenaires dès que DE et TI sont extraits ensemble. On dérive
    plutôt "Domestique"/"Partenaire" à partir du flux -- pour ISQ,
    Domestique n'a qu'une seule valeur (Québec) et le menu ne s'affiche
    même pas (comme Flux quand un seul est extrait) ; pour CIMT/Census,
    Domestique varie (provinces / états) et le menu apparaît."""
    df_travail = df.copy()

    if source_symetrique(source):
        candidats = [("flux", "Flux", None), ("origine", "Pays 1", noms_geo),
                     ("destination", "Pays 2", noms_geo), ("hs6", "Code SH", None)]
    else:
        est_ti = df_travail.get("flux", pd.Series(dtype=str)) == "TI"
        df_travail["_domestique"] = df_travail["origine"].where(~est_ti, df_travail["destination"])
        df_travail["_partenaire"] = df_travail["destination"].where(~est_ti, df_travail["origine"])
        candidats = [("flux", "Flux", None), ("_domestique", "Domestique", noms_geo),
                     ("_partenaire", "Partenaire", noms_geo), ("hs6", "Code SH", None)]

    dimensions_actives = [(col, lib, noms) for col, lib, noms in candidats
                          if col in df_travail.columns and df_travail[col].nunique() > 1]

    df_filtre = df_travail
    if dimensions_actives:
        colonnes_widgets = st.columns(len(dimensions_actives))
        for col_widget, (colonne, libelle, noms) in zip(colonnes_widgets, dimensions_actives):
            with col_widget:
                choix = _selecteur_dimension(df_travail, colonne, libelle, source, noms)
            df_filtre = df_filtre[df_filtre[colonne].isin(choix)]

    if df_filtre.empty:
        st.info("Aucune série ne correspond à cette combinaison de filtres.")
        return

    df_graph = df_filtre.copy()
    df_graph["_serie"] = _construire_libelles_series(df_graph, noms_geo)

    MAX_SERIES_GRAPHIQUE = 15
    toutes_series = df_graph["_serie"].unique().tolist()
    derniere_annee = df_graph["annee"].max()
    ordre = (
        df_graph[df_graph["annee"] == derniere_annee]
        .groupby("_serie")["valeur"].sum()
        .sort_values(ascending=False)
        .index.tolist()
    )
    for s in toutes_series:  # séries absentes de la dernière année -- gardées, en fin d'ordre
        if s not in ordre:
            ordre.append(s)

    if len(ordre) > MAX_SERIES_GRAPHIQUE:
        series_affichees = ordre[:MAX_SERIES_GRAPHIQUE]
        st.caption(
            f"⚠️ {len(ordre)} séries correspondent à ces filtres — affichage limité aux "
            f"{MAX_SERIES_GRAPHIQUE} plus grandes (dernière année). Affine les menus "
            f"ci-dessus pour une vue complète."
        )
    else:
        series_affichees = ordre

    if avec_variation:
        choix_mesure = st.radio(
            "Mesures affichées", options=["Valeur", "Variation annuelle", "Les deux"],
            index=2, horizontal=True, key=f"graph_mesure_{source}",
        )
        mode = {"Valeur": "valeur", "Variation annuelle": "variation", "Les deux": "les_deux"}[choix_mesure]
    else:
        mode = "valeur"

    echelle_log = False
    if mode != "variation":
        echelle_log = st.checkbox(
            "Échelle logarithmique (axe Valeur)", key=f"graph_log_{source}",
            help="Utile quand une même série varie sur plusieurs ordres de grandeur "
                 "(ex. 100 000 $ à 37 M$) -- en linéaire, les petites années s'aplatissent "
                 "près de zéro dès qu'une année beaucoup plus élevée survient.",
        )
        if echelle_log:
            selection_df = df_graph[df_graph["_serie"].isin(series_affichees)]
            if (selection_df["valeur"] <= 0).any():
                st.caption(
                    "⚠️ Au moins une année à 0 $ (ou négative) dans la sélection -- "
                    "ce point ne peut pas s'afficher en échelle log (le log de 0 n'existe "
                    "pas) et sera simplement absent du graphique."
                )

    if mode == "les_deux":
        st.caption("Trait plein = Valeur (axe gauche) · Pointillé = Variation annuelle % (axe droit) "
                   "— seules les graduations de l'axe Valeur sont affichées.")

    fig = _graphique_ligne_temporelle(df_graph, series_affichees, mode, unite, echelle_log)
    st.plotly_chart(fig, width='stretch')


def _afficher_resultats(source: str, cle_session: str) -> None:
    """Affiche les résultats dans le corps principal (pleine largeur —
    plus de colonne partagée avec les filtres, désormais dans la sidebar)."""
    if NIVEAUX_SOURCES.get(source) == "test" and not MODE_TEST:
        st.warning(
            f"🧪 Données synthétiques (non réelles) — vrai parquet introuvable pour {source}.",
            icon="🧪",
        )

    df = st.session_state.get(cle_session, pd.DataFrame())

    if df.empty:
        st.info("Configure tes filtres dans la barre latérale, puis clique **Extraire**.")
        return

    noms_geo = referentiel_geo()
    avec_variation = "variation_pct" in df.columns
    avec_part_marche = "part_marche_pct" in df.columns
    avec_rang = "rang" in df.columns

    # Devise GELÉE à l'extraction (voir afficher_onglet_directionnel /
    # afficher_onglet_symetrique) -- pas _devise_choisie() en direct, sinon
    # le libellé change quand on bouge le sélecteur global sans ré-extraire,
    # alors que les valeurs affichées restent dans l'ancienne devise.
    unite_affichee = libelle_unite(source, st.session_state.get(f"{cle_session}_devise"))
    if "devise_affichee" in df.columns:
        n_non_convertis = df["devise_affichee"].astype(str).str.contains("taux manquant").sum()
        if n_non_convertis:
            annees_manquantes = sorted(
                df.loc[df["devise_affichee"].astype(str).str.contains("taux manquant"), "annee"].unique().tolist()
            )
            st.warning(
                f"⚠️ Taux de change introuvable pour {annees_manquantes} — "
                f"{n_non_convertis} ligne(s) affichée(s) dans leur devise native "
                f"plutôt que convertie(s).",
                icon="⚠️",
            )

    df_principal = mettre_en_forme_principal(df, noms_geo, avec_variation=avec_variation)
    df_part_marche = mettre_en_forme_metrique(df, "part_marche_pct", noms_geo) if avec_part_marche else pd.DataFrame()
    df_rang = mettre_en_forme_metrique(df, "rang", noms_geo) if avec_rang else pd.DataFrame()

    n_groupes = df_principal["Mesure"].eq("Valeur").sum() if "Mesure" in df_principal.columns else len(df_principal)
    st.subheader(f"Résultats — {n_groupes:,} série(s) ({unite_affichee})")

    onglet_tableau, onglet_graphiques = st.tabs(["📄 Tableau", "📈 Graphiques"])

    with onglet_tableau:
        st.dataframe(formater_pour_ecran(df_principal), width='stretch', height=420)

        if avec_part_marche:
            st.caption("Part de marché (%) — tableau séparé, une colonne par année")
            st.dataframe(df_part_marche, width='stretch', height=200)
        if avec_rang:
            st.caption("Rang — tableau séparé, une colonne par année")
            st.dataframe(df_rang, width='stretch', height=200)

    with onglet_graphiques:
        _afficher_graphiques(df, noms_geo, avec_variation, unite_affichee, source)

    tables_excel = {"Extraction": df_principal}
    if avec_part_marche:
        tables_excel["Part de marché"] = df_part_marche
    if avec_rang:
        tables_excel["Rang"] = df_rang

    col1, col2, _ = st.columns([1, 1, 2])
    with col1:
        st.download_button(
            "📥 Excel", data=exporter_excel(tables_excel, unite_affichee),
            file_name=f"extraction_{source.lower()}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            width='stretch', key=f"dl_xlsx_{source}",
            help="Part de marché et Rang, s'ils sont cochés, sont sur des feuilles séparées.",
        )
    with col2:
        st.download_button(
            "📥 CSV", data=exporter_csv(df_principal),
            file_name=f"extraction_{source.lower()}.csv",
            mime="text/csv", width='stretch', key=f"dl_csv_{source}",
            help="Tableau principal seulement — Part de marché/Rang disponibles en Excel.",
        )