"""
export.py — Mise en forme et génération de fichiers d'export
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Objectif : que l'export SOIT la version finale (en-têtes clairs, colonnes
ajustées, gel des volets) — pas un point de départ à remanier dans Excel
avant de pouvoir l'utiliser.

Deux formes de tableau, réutilisées à l'identique pour l'écran ET l'export
(impossible qu'ils divergent) :
  - mettre_en_forme_principal() : tableau principal, une colonne par année,
    Valeur et Variation annuelle (%) empilées en DEUX lignes par groupe
    (pas deux colonnes) — la ligne Variation suit immédiatement sa ligne
    Valeur. CAGR en colonnes de fin, rempli seulement sur la ligne Valeur.
  - mettre_en_forme_metrique() : tableau séparé à une seule métrique par
    année (Part de marché, Rang) — une ligne par groupe, une colonne par
    année, pas de logique d'empilement (n'a pas de sens pour ces métriques).
"""

from io import BytesIO
import pandas as pd

NOMS_COLONNES_AFFICHAGE = {
    "annee": "Année", "source": "Source", "flux": "Flux",
    "origine": "Origine", "type_ori": "Type origine",
    "destination": "Destination", "type_dest": "Type destination",
    "hs6": "Code HS6", "valeur": "Valeur",
    "variation_pct": "Variation ann. (%)",
    "cagr_5ans_pct": "TCAC (%)", "n_annees_reel": "Années (TCAC)",
    "part_marche_pct": "Part de marché (%)", "rang": "Rang",
}

_CLES_IDENTITE = ["flux", "origine", "destination", "hs6"]


def _convertir_noms(df: pd.DataFrame, noms_geo: dict[str, str]) -> pd.DataFrame:
    df = df.copy()
    df["origine"] = df["origine"].map(lambda c: noms_geo.get(c, c))
    df["destination"] = df["destination"].map(lambda c: noms_geo.get(c, c))
    return df


def _colonnes_annees(df: pd.DataFrame) -> list[str]:
    """Colonnes dont l'en-tête est une année brute (ex: '2019') — pas
    'Année', pas les autres colonnes."""
    return [c for c in df.columns if c.isdigit() and len(c) == 4]


def _formater_montant(x) -> str | None:
    """Formate un montant avec des espaces insécables comme séparateur de
    milliers (ex: 1356867 -> '1 356 867'), convention typographique
    française — U+00A0, garanti peu importe le navigateur/OS, contrairement
    au format Excel qui dépend des paramètres régionaux de qui l'ouvre."""
    if x is None or pd.isna(x):
        return None
    return f"{x:,.0f}".replace(",", "\u00a0")


def formater_pour_ecran(df_principal: pd.DataFrame) -> pd.DataFrame:
    """Copie du tableau principal (déjà mis en forme, valeurs NUMÉRIQUES)
    où les cellules de la ligne 'Valeur' deviennent du texte avec espace
    insécable — pour l'affichage à l'écran SEULEMENT. Les exports (Excel,
    CSV) continuent d'utiliser la version numérique d'origine, pas
    celle-ci — c'est la seule différence entre écran et export dans cette
    app, faite exprès (Excel garde de vrais nombres utilisables, l'écran
    garantit le séparateur que Streamlit ne peut pas offrir nativement).

    Toute la colonne (pas seulement la ligne Valeur) est convertie en texte
    homogène — une colonne qui mélange str (Valeur) et float (Variation)
    fait planter la sérialisation interne de Streamlit vers Arrow (elle
    s'en sort par un correctif automatique, mais avec une erreur bruyante
    dans les logs) — éviter le mélange de types est plus propre que de
    compter sur ce correctif."""
    if df_principal.empty or "Mesure" not in df_principal.columns:
        return df_principal
    df = df_principal.copy()
    colonnes_annees = _colonnes_annees(df)

    def _formater_cellule(x, mesure: str):
        if pd.isna(x):
            return None
        return _formater_montant(x) if mesure == "Valeur" else f"{x:.2f}"

    for col in colonnes_annees:
        df[col] = [
            _formater_cellule(x, mesure) for x, mesure in zip(df[col], df["Mesure"])
        ]
    return df


def mettre_en_forme_principal(
    df: pd.DataFrame, noms_geo: dict[str, str], avec_variation: bool
) -> pd.DataFrame:
    """
    Tableau principal : une colonne par année, Valeur et Variation annuelle
    (%) empilées en DEUX LIGNES par groupe (flux/origine/destination/hs6)
    plutôt qu'en colonnes séparées — la colonne 'Mesure' indique laquelle
    des deux. La ligne Variation suit toujours immédiatement sa ligne
    Valeur (ordre de construction, pas un tri après coup).

    Les montants de la ligne Valeur restent de VRAIS NOMBRES (pas du
    texte) — utilisables dans une formule Excel, triables normalement.
    L'export Excel leur applique un format d'affichage '#,##0' qui montre
    un séparateur de milliers selon les paramètres régionaux de l'Excel
    qui ouvre le fichier (espace pour un Excel en français, virgule pour
    un Excel en anglais — pas garanti, mais reste un vrai nombre). À
    l'écran (Streamlit), aucun séparateur n'est possible du tout — limite
    documentée de st.dataframe, pas un choix de ce module.

    CAGR (et son nombre d'années réel) en colonnes à la toute fin, remplies
    UNIQUEMENT sur la ligne Valeur (vides sur la ligne Variation) — c'est
    une métrique par SÉRIE, pas par année, ça n'a pas de sens de la répéter
    ou de l'associer à la ligne Variation.
    """
    if df.empty:
        return df

    df = _convertir_noms(df, noms_geo)
    cles = [c for c in _CLES_IDENTITE if c in df.columns]
    annees = sorted(df["annee"].dropna().unique())

    colonne_cagr = next((c for c in df.columns if c.startswith("cagr_") and c.endswith("ans_pct")), None)
    colonnes_serie = ([colonne_cagr] if colonne_cagr else []) + (
        ["n_annees_reel"] if "n_annees_reel" in df.columns else []
    )
    a_variation = avec_variation and "variation_pct" in df.columns

    lignes = []
    for cles_valeurs, sous in df.groupby(cles, dropna=False, sort=False):
        if not isinstance(cles_valeurs, tuple):
            cles_valeurs = (cles_valeurs,)
        sous = sous.set_index("annee")
        base_dict = dict(zip(cles, cles_valeurs))

        ligne_valeur = {**base_dict, "Mesure": "Valeur"}
        for annee in annees:
            ligne_valeur[str(annee)] = sous["valeur"].get(annee)
        for col_serie in colonnes_serie:
            if col_serie in sous.columns:
                valeurs = sous[col_serie].dropna()
                ligne_valeur[col_serie] = valeurs.iloc[0] if not valeurs.empty else None
            else:
                ligne_valeur[col_serie] = None
        lignes.append(ligne_valeur)

        if a_variation:
            ligne_variation = {**base_dict, "Mesure": "Variation annuelle (%)"}
            for annee in annees:
                ligne_variation[str(annee)] = sous["variation_pct"].get(annee)
            for col_serie in colonnes_serie:
                ligne_variation[col_serie] = None  # vide sur la ligne Variation, par design
            lignes.append(ligne_variation)

    resultat = pd.DataFrame(lignes)
    return resultat.rename(columns=NOMS_COLONNES_AFFICHAGE)


def mettre_en_forme_metrique(df: pd.DataFrame, colonne: str, noms_geo: dict[str, str]) -> pd.DataFrame:
    """
    Tableau séparé pour UNE métrique par année qui n'a pas de logique
    Valeur/Variation à empiler (Part de marché, Rang) — une ligne par
    groupe, une colonne par année contenant directement cette métrique.
    """
    if df.empty or colonne not in df.columns:
        return pd.DataFrame()

    df = _convertir_noms(df, noms_geo)
    cles = [c for c in _CLES_IDENTITE if c in df.columns]
    annees = sorted(df["annee"].dropna().unique())

    base = df[cles].drop_duplicates(subset=cles).reset_index(drop=True)
    for annee in annees:
        sous_annee = df[df["annee"] == annee]
        serie = sous_annee.set_index(cles)[colonne].rename(str(annee))
        base = base.merge(serie, on=cles, how="left")

    return base.rename(columns=NOMS_COLONNES_AFFICHAGE)


def exporter_excel(tables: dict[str, pd.DataFrame], note_unite: str) -> bytes:
    """Génère un .xlsx avec UNE FEUILLE PAR TABLE fournie (ex: "Extraction",
    "Part de marché", "Rang") — chaque table déjà mise en forme par
    mettre_en_forme_principal()/mettre_en_forme_metrique(). Tables vides
    ignorées.

    Mise en forme (beauté ET praticité -- pas un compromis, les deux
    viennent des mêmes leviers) :
      - Vrai Tableau Excel (ListObject) sur chaque feuille -- filtre/tri
        natifs, bandes de couleur intégrées, plage nommée qui s'étend
        automatiquement. Remplace le remplissage manuel plutôt que de
        s'y ajouter.
      - Bandes de couleur par PAIRE (Valeur+Variation), pas par ligne --
        la structure empilée n'est pas visuellement évidente ligne par
        ligne sinon. Table native SANS bandes pour ces feuilles (bandes
        gérées manuellement) ; bandes NATIVES pour les feuilles métrique
        simples (Part de marché/Rang, 1 ligne = 1 groupe, la bande
        native suffit).
      - Bordure fine au-dessus de chaque nouveau groupe -- séparateur
        visuel léger entre les séries.
      - Cellules numériques centrées horizontal+vertical (sur demande
        explicite) ; colonnes d'identité (texte) alignées à gauche,
        centrées verticalement pour la cohérence des lignes.
      - Gel des volets sur LIGNES ET COLONNES -- jusqu'à la première
        colonne d'année, pour garder les colonnes d'identité visibles en
        scrollant à travers plusieurs années.
      - Couleur d'onglet par feuille reconnue (Extraction/Part de
        marché/Rang) -- navigation plus rapide entre feuilles.

    Import openpyxl différé (dans la fonction, pas en haut du module) --
    évite un conflit bas niveau observé entre openpyxl et DuckDB quand les
    deux sont chargés dans le même contexte avant tout appel Excel réel."""
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.table import Table, TableStyleInfo

    COULEURS_ONGLETS = {
        "Extraction": "1F4E78", "Part de marché": "2E7D32", "Rang": "B8860B",
    }
    FOND_ENTETE = PatternFill(start_color="E8EAED", end_color="E8EAED", fill_type="solid")
    FOND_BANDE_GROUPE = PatternFill(start_color="F2F5FA", end_color="F2F5FA", fill_type="solid")
    BORDURE_GROUPE = Side(style="thin", color="B7B7B7")
    COLONNES_TEXTE = {"Flux", "Origine", "Type origine", "Destination", "Type destination",
                       "Code HS6", "Mesure", "Source"}

    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for compteur_feuille, (nom_feuille, df_table) in enumerate(tables.items()):
            if df_table is None or df_table.empty:
                continue
            nom_feuille_court = nom_feuille[:31]  # limite Excel
            df_table.to_excel(writer, sheet_name=nom_feuille_court, index=False, startrow=1)
            ws = writer.sheets[nom_feuille_court]

            ws.cell(row=1, column=1, value=f"Unités : {note_unite}").font = Font(italic=True, size=9)

            nb_lignes = len(df_table)
            nb_colonnes = len(df_table.columns)
            ligne_entete = 2
            premiere_ligne_donnees = 3
            derniere_ligne_donnees = premiere_ligne_donnees + nb_lignes - 1
            a_mesure = "Mesure" in df_table.columns

            # ── En-têtes : centrées horizontal + vertical, gras, fond gris ──
            for col_idx in range(1, nb_colonnes + 1):
                cellule = ws.cell(row=ligne_entete, column=col_idx)
                cellule.font = Font(bold=True)
                cellule.fill = FOND_ENTETE
                cellule.alignment = Alignment(horizontal="center", vertical="center")

            # ── Largeur des colonnes ──
            for col_idx, nom_col in enumerate(df_table.columns, start=1):
                lettre = get_column_letter(col_idx)
                largeur_contenu = df_table[nom_col].astype(str).str.len().max()
                largeur = max(len(str(nom_col)), int(largeur_contenu) if pd.notna(largeur_contenu) else 10) + 2
                ws.column_dimensions[lettre].width = min(largeur, 40)

            # ── Alignement des cellules de données : chiffres centrés,
            # texte (identité) aligné à gauche mais centré verticalement ──
            for row_idx in range(premiere_ligne_donnees, derniere_ligne_donnees + 1):
                for col_idx, nom_col in enumerate(df_table.columns, start=1):
                    cellule = ws.cell(row_idx, col_idx)
                    if nom_col in COLONNES_TEXTE:
                        cellule.alignment = Alignment(horizontal="left", vertical="center")
                    else:
                        cellule.alignment = Alignment(horizontal="center", vertical="center")

            # ── Formats numériques ──
            colonnes_annees = _colonnes_annees(df_table)
            if a_mesure and colonnes_annees:
                # '#,##0' seulement sur la ligne "Valeur" (pas "Variation
                # annuelle (%)", qui partage les mêmes colonnes mais reste
                # un pourcentage sans format spécial imposé).
                idx_colonnes_annees = [df_table.columns.get_loc(c) + 1 for c in colonnes_annees]
                for i, valeur_mesure in enumerate(df_table["Mesure"]):
                    if valeur_mesure == "Valeur":
                        ligne_excel = premiere_ligne_donnees + i
                        for col_idx in idx_colonnes_annees:
                            ws.cell(ligne_excel, col_idx).number_format = "#,##0"
            elif not a_mesure and colonnes_annees:
                # Feuilles métrique simples (Part de marché/Rang) -- pas de
                # colonne "Mesure" pour distinguer, le format dépend du nom
                # de la feuille. Pas de format Excel "%" natif : les valeurs
                # sont déjà en points de pourcentage (12.3, pas 0.123) --
                # appliquer "%" les multiplierait par 100 par erreur.
                format_annees = "0" if "rang" in nom_feuille.lower() else "0.0"
                for col in colonnes_annees:
                    col_idx = df_table.columns.get_loc(col) + 1
                    for row_idx in range(premiere_ligne_donnees, derniere_ligne_donnees + 1):
                        ws.cell(row_idx, col_idx).number_format = format_annees

            # ── Bandes de couleur PAR GROUPE (paire Valeur/Variation) +
            # bordure de séparation -- seulement pour les feuilles avec
            # "Mesure" (empilement) ; les feuilles métrique simples (1 ligne
            # = 1 groupe) utilisent la bande NATIVE du Tableau Excel à la
            # place (showRowStripes=True plus bas). ──
            if a_mesure:
                cles_identite = [c for c in ["Flux", "Origine", "Destination", "Code HS6"]
                                  if c in df_table.columns]
                cle_precedente = None
                bande_active = False
                for i in range(nb_lignes):
                    ligne_excel = premiere_ligne_donnees + i
                    cle_courante = tuple(df_table.iloc[i][c] for c in cles_identite) if cles_identite else i
                    nouveau_groupe = cle_courante != cle_precedente
                    if nouveau_groupe:
                        bande_active = not bande_active
                        for col_idx in range(1, nb_colonnes + 1):
                            cellule = ws.cell(ligne_excel, col_idx)
                            b = cellule.border
                            cellule.border = Border(top=BORDURE_GROUPE, left=b.left,
                                                     right=b.right, bottom=b.bottom)
                    if bande_active:
                        for col_idx in range(1, nb_colonnes + 1):
                            ws.cell(ligne_excel, col_idx).fill = FOND_BANDE_GROUPE
                    cle_precedente = cle_courante

            # ── Tableau Excel natif (filtre/tri, plage nommée) ──
            plage = f"A{ligne_entete}:{get_column_letter(nb_colonnes)}{derniere_ligne_donnees}"
            nom_table = f"T_{compteur_feuille}_{nom_feuille_court}"
            nom_table = "".join(c if c.isalnum() else "_" for c in nom_table)[:31]
            tableau = Table(displayName=nom_table, ref=plage)
            tableau.tableStyleInfo = TableStyleInfo(
                name="TableStyleLight1", showRowStripes=not a_mesure,
                showFirstColumn=False, showLastColumn=False, showColumnStripes=False,
            )
            ws.add_table(tableau)

            # ── Couleur d'onglet ──
            couleur_onglet = COULEURS_ONGLETS.get(nom_feuille)
            if couleur_onglet:
                ws.sheet_properties.tabColor = couleur_onglet

            # ── Gel des volets : lignes ET colonnes -- jusqu'à la première
            # colonne d'année, pour garder les colonnes d'identité visibles
            # en scrollant à travers plusieurs années. ──
            if colonnes_annees:
                idx_premiere_annee = df_table.columns.get_loc(colonnes_annees[0]) + 1
                lettre_gel = get_column_letter(idx_premiere_annee)
            else:
                lettre_gel = "A"
            ws.freeze_panes = f"{lettre_gel}{premiere_ligne_donnees}"

    return buffer.getvalue()


def exporter_csv(df_principal: pd.DataFrame) -> bytes:
    """CSV du tableau PRINCIPAL uniquement (un CSV = une seule table par
    nature — les tableaux Part de marché/Rang, s'il y en a, ne sont
    disponibles qu'en Excel, en feuilles séparées)."""
    return df_principal.to_csv(index=False).encode("utf-8-sig")  # BOM pour Excel FR