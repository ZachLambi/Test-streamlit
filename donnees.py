"""
donnees.py — Couche de données pour le dashboard bdd universelle
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Interroge les parquets des 4 sources directement via DuckDB (pas d'import
dans une base — DuckDB lit les parquets sur disque/GCS avec pushdown de
prédicats) et calcule les métriques dérivées sur le résultat déjà filtré.

IMPORTANT — unités non harmonisées entre sources (voir décision prise) :
ISQ/CIMT en CAD, Census/BACI en USD (BACI en milliers USD en plus). Ce
module NE CONVERTIT RIEN — il retourne les valeurs telles quelles avec la
source explicite sur chaque ligne. L'interface doit afficher clairement la
devise/unité par source plutôt que de laisser croire à un total comparable.
"""

from pathlib import Path
import duckdb
import pandas as pd
import streamlit as st

# ── Configuration des chemins parquet par source ─────────────────────────────
# À ajuster une fois les fichiers migrés sur GCS (remplacer par des URLs
# gs://... — DuckDB lit gs:// nativement via l'extension httpfs).
#
# Résolution en cascade, sans flag à activer/désactiver à la main — juste
# une détection de ce qui est réellement présent sur le disque, dans
# l'ordre de préférence suivant :
#   1. Chemin Drive réel (exécution dans Colab, Drive monté)
#   2. Vrais parquets déposés localement dans data/ (nom réel inchangé —
#      ex: isq_annuel.parquet — utile pour tester en dehors de Colab sans
#      attendre la mise en place de GCS)
#   3. Données synthétiques dans test_data/ (dernier recours, pour valider
#      l'interface quand aucune vraie donnée n'est disponible)
_ICI = Path(__file__).resolve().parent
_DOSSIER_DATA_LOCALE = _ICI / "data"
_DOSSIER_TEST = _ICI / "test_data"

_NOMS_FICHIERS_REELS = {
    "ISQ": "isq_annuel.parquet", "CIMT": "cimt_annuel.parquet",
    "CENSUS": "census_sh6_annuel.parquet", "BACI": "baci_annuel.parquet",
}

_CHEMINS_DRIVE = {
    src: f"/content/drive/MyDrive/Scripts_de_récolte_et_analyse_de_données/Base de données universelle/{src if src != 'CENSUS' else 'Census'}/Parquets/{nom}"
    for src, nom in _NOMS_FICHIERS_REELS.items()
}

_FICHIERS_TEST = {
    "ISQ": "isq_test.parquet", "CIMT": "cimt_test.parquet",
    "CENSUS": "census_test.parquet", "BACI": "baci_test.parquet",
}


def _resoudre_chemin(source: str) -> tuple[str, str]:
    """Retourne (chemin, niveau) où niveau est 'drive', 'local_reel' ou 'test'."""
    chemin_drive = Path(_CHEMINS_DRIVE[source])
    if chemin_drive.exists():
        return str(chemin_drive), "drive"

    chemin_local_reel = _DOSSIER_DATA_LOCALE / _NOMS_FICHIERS_REELS[source]
    if chemin_local_reel.exists():
        return str(chemin_local_reel), "local_reel"

    return str(_DOSSIER_TEST / _FICHIERS_TEST[source]), "test"


_RESOLUTION = {src: _resoudre_chemin(src) for src in _NOMS_FICHIERS_REELS}
SOURCES_PARQUET = {src: chemin for src, (chemin, _) in _RESOLUTION.items()}
NIVEAUX_SOURCES = {src: niveau for src, (_, niveau) in _RESOLUTION.items()}

# Mode test seulement si AUCUNE source n'a de vraies données (ni Drive ni
# dépôt local réel) — sinon on considère qu'on travaille avec de vraies
# données, même partiellement.
MODE_TEST = all(niveau == "test" for niveau in NIVEAUX_SOURCES.values())

# Devise/unité par source — affichée à côté des valeurs dans l'UI
UNITE_PAR_SOURCE = {
    "ISQ": "CAD", "CIMT": "CAD", "CENSUS": "USD", "BACI": "milliers USD",
}


def _con():
    """Connexion DuckDB partagée et réutilisée (pas une nouvelle connexion
    par appel) — ouvrir/fermer une connexion à répétition à chaque rerun
    Streamlit s'est révélé provoquer un vrai segfault dans libarrow (bug
    bas niveau partagé par DuckDB et pandas/pyarrow, pas un bug applicatif),
    observé en conditions de test. Une connexion longue-durée élimine ce
    churn et le risque associé."""
    global _CONNEXION_PARTAGEE
    if _CONNEXION_PARTAGEE is None:
        _CONNEXION_PARTAGEE = duckdb.connect()
    return _CONNEXION_PARTAGEE


_CONNEXION_PARTAGEE = None


def _mtime(chemin: str) -> float:
    """Horodatage de dernière modification — inclus dans la clé de cache
    pour invalider automatiquement si le parquet est recompilé, sans TTL
    arbitraire à deviner."""
    p = Path(chemin)
    return p.stat().st_mtime if p.exists() else 0.0


@st.cache_data(show_spinner=False)
def _lister_annees_impl(chemin: str, _mtime_cle: float) -> tuple[int, int]:
    con = _con()
    row = con.execute("SELECT MIN(annee), MAX(annee) FROM read_parquet(?)", [chemin]).fetchone()
    return (int(row[0]), int(row[1])) if row and row[0] is not None else (2011, 2025)


def lister_annees_disponibles(source: str, chemins: dict[str, str] | None = None) -> tuple[int, int]:
    """Retourne (annee_min, annee_max) réellement présentes dans le parquet
    de cette source — pas une plage codée en dur. Mis en cache par
    (chemin, mtime), même logique que les autres fonctions lister_*."""
    chemins = chemins or SOURCES_PARQUET
    chemin = chemins.get(source)
    if not chemin or not Path(chemin).exists():
        return (2011, 2025)
    return _lister_annees_impl(chemin, _mtime(chemin))


@st.cache_data(show_spinner=False)
def _lister_flux_impl(chemin: str, _mtime_cle: float) -> list[str]:
    con = _con()
    df = con.execute("SELECT DISTINCT flux FROM read_parquet(?) ORDER BY flux", [chemin]).fetchdf()
    return df["flux"].tolist()


def lister_flux_disponibles(source: str, chemins: dict[str, str] | None = None) -> list[str]:
    """Flux réellement présents dans le parquet de cette source (pas une
    liste codée en dur — CIMT n'a pas TE, BACI n'a que TE, etc.). Mis en
    cache par (chemin, mtime) — pas re-questionné à chaque interaction UI,
    seulement si le fichier a changé depuis la dernière recompilation."""
    chemins = chemins or SOURCES_PARQUET
    chemin = chemins.get(source)
    if not chemin or not Path(chemin).exists():
        return []
    return _lister_flux_impl(chemin, _mtime(chemin))


@st.cache_data(show_spinner=False)
def _lister_codes_hs_impl(chemin: str, _mtime_cle: float) -> list[str]:
    con = _con()
    df = con.execute("SELECT DISTINCT hs6 FROM read_parquet(?) ORDER BY hs6", [chemin]).fetchdf()
    return df["hs6"].tolist()


def lister_codes_hs(source: str, chemins: dict[str, str] | None = None) -> list[str]:
    """Codes HS6 réellement présents dans le parquet de cette source — pas
    une nomenclature complète codée en dur (on n'a pas de référentiel de
    noms de produits, contrairement au référentiel géo). Mis en cache par
    (chemin, mtime), même logique que les autres fonctions lister_*."""
    chemins = chemins or SOURCES_PARQUET
    chemin = chemins.get(source)
    if not chemin or not Path(chemin).exists():
        return []
    return _lister_codes_hs_impl(chemin, _mtime(chemin))


def codes_hs_par_niveau(source: str, chemins: dict[str, str] | None = None) -> dict[int, list[str]]:
    """Retourne {2: [...], 4: [...], 6: [...]} — les codes SH2 (chapitre) et
    SH4 (position) sont dérivés par TRONCATURE des vrais codes SH6 présents
    (dédupliqués), pas une nomenclature complète codée en dur. Si un
    chapitre SH2 n'a aucun produit réellement échangé dans cette source, il
    n'apparaît simplement pas — cohérent avec le principe déjà appliqué
    partout ailleurs (années, partenaires) de ne montrer que ce qui existe
    vraiment dans les données."""
    codes_6 = lister_codes_hs(source, chemins)
    return {
        2: sorted({c[:2] for c in codes_6 if len(c) >= 2}),
        4: sorted({c[:4] for c in codes_6 if len(c) >= 4}),
        6: codes_6,
    }


# ═══════════════════════════════════════════════════════════════════════════
# RÉFÉRENTIEL GÉOGRAPHIQUE — correspondance code -> nom lisible, + statut actif
# ═══════════════════════════════════════════════════════════════════════════
# Cherche referentiel_geo.csv (colonnes : code, nom, actif) déposé par
# l'utilisateur à la racine du repo. Si absent, repli propre : le code sert
# de "nom" et aucun code n'est considéré inactif (pas de filtrage) — pas de
# flag à activer/désactiver, détection automatique comme le reste des
# résolutions de chemins.
_CHEMIN_REFERENTIEL_CSV = _ICI / "referentiel_geo.csv"


@st.cache_data(show_spinner=False)
def _charger_referentiel_geo(_mtime_cle: float) -> tuple[dict[str, str], set[str]]:
    """Retourne (noms {code: nom}, codes_inactifs {code, ...})."""
    if _CHEMIN_REFERENTIEL_CSV.exists():
        try:
            df_ref = pd.read_csv(_CHEMIN_REFERENTIEL_CSV, dtype=str)
            col_code = next((c for c in df_ref.columns if c.lower() in ("code", "code_geo")), None)
            col_nom = next((c for c in df_ref.columns if c.lower() in ("nom", "name", "nom_pays")), None)
            col_actif = next((c for c in df_ref.columns if c.lower() == "actif"), None)
            if col_code and col_nom:
                noms = dict(zip(df_ref[col_code], df_ref[col_nom]))
                inactifs = set()
                if col_actif:
                    inactifs = set(df_ref.loc[df_ref[col_actif].astype(str).str.lower() == "false", col_code])
                return noms, inactifs
        except Exception:
            pass
    return {}, set()


def referentiel_geo() -> dict[str, str]:
    """Dict {code: nom}. Vide si aucun référentiel trouvé — les appelants
    doivent utiliser .get(code, code) pour retomber sur le code par défaut."""
    mtime = _mtime(str(_CHEMIN_REFERENTIEL_CSV)) if _CHEMIN_REFERENTIEL_CSV.exists() else 0.0
    return _charger_referentiel_geo(mtime)[0]


def codes_geo_inactifs() -> set[str]:
    """Ensemble des codes marqués actif=False dans le référentiel — vide
    si aucun référentiel trouvé (aucun filtrage dans ce cas)."""
    mtime = _mtime(str(_CHEMIN_REFERENTIEL_CSV)) if _CHEMIN_REFERENTIEL_CSV.exists() else 0.0
    return _charger_referentiel_geo(mtime)[1]


REFERENTIEL_GEO_DISPONIBLE = _CHEMIN_REFERENTIEL_CSV.exists()


# ═══════════════════════════════════════════════════════════════════════════
# RÉFÉRENTIEL PRODUITS — correspondance code SH (2, 4 ou 6 chiffres) -> description
# ═══════════════════════════════════════════════════════════════════════════
# Cherche referentiel_produits.csv (colonnes : code, description) déposé par
# l'utilisateur à la racine du repo -- même pattern que referentiel_geo.csv :
# un seul dict plat {code: description}, peu importe la longueur du code
# (2/4/6 chiffres, correspondance exacte -- pas de préfixe ici, contrairement
# à hs6_prefixes côté extraction). Si absent, repli propre : le code sert de
# "description" (via .get(code, code) côté appelant), aucun flag à activer.
_CHEMIN_REFERENTIEL_PRODUITS_CSV = _ICI / "referentiel_produits.csv"


@st.cache_data(show_spinner=False)
def _charger_referentiel_produits(_mtime_cle: float) -> dict[str, str]:
    """Retourne {code: description}. Dict vide si le CSV est introuvable ou
    si les colonnes attendues ne sont pas trouvées."""
    if _CHEMIN_REFERENTIEL_PRODUITS_CSV.exists():
        try:
            df_ref = pd.read_csv(_CHEMIN_REFERENTIEL_PRODUITS_CSV, dtype=str)
            col_code = next((c for c in df_ref.columns if c.lower() in ("code", "code_sh", "hs6", "hs")), None)
            col_desc = next((c for c in df_ref.columns if c.lower() in ("description", "desc", "libelle", "nom")), None)
            if col_code and col_desc:
                # .strip() sur les codes -- un espace résiduel (fréquent après
                # un copier-coller Excel) casserait le .get(code, code) exact
                # côté appelant sans aucune erreur visible, juste une
                # description manquante silencieuse.
                codes = df_ref[col_code].astype(str).str.strip()
                descriptions = df_ref[col_desc].astype(str).str.strip()
                return dict(zip(codes, descriptions))
        except Exception:
            pass
    return {}


def referentiel_produits() -> dict[str, str]:
    """Dict {code: description}, code SH de 2, 4 ou 6 chiffres selon la
    ligne. Vide si aucun référentiel trouvé -- les appelants doivent
    utiliser .get(code, code) ou .get(code, "") pour retomber proprement."""
    mtime = _mtime(str(_CHEMIN_REFERENTIEL_PRODUITS_CSV)) if _CHEMIN_REFERENTIEL_PRODUITS_CSV.exists() else 0.0
    return _charger_referentiel_produits(mtime)


REFERENTIEL_PRODUITS_DISPONIBLE = _CHEMIN_REFERENTIEL_PRODUITS_CSV.exists()


# ═══════════════════════════════════════════════════════════════════════════
# TAUX DE CHANGE ANNUEL CAD/USD — CONVERSION DE DEVISE
# ═══════════════════════════════════════════════════════════════════════════
# taux_change_cad_usd.csv : (annee, cad_pour_1_usd) -- alimenté par
# taux_change_update.py (pipeline Colab, API Valet de la Banque du Canada).
# Directement à la racine du repo, comme referentiel_geo.csv -- un seul
# fichier plat, pas de sous-dossier dédié.
_CHEMIN_TAUX_CHANGE_CSV = _ICI / "taux_change_cad_usd.csv"


@st.cache_data(show_spinner=False)
def _charger_taux_change(_mtime_cle: float) -> dict[int, float]:
    """Retourne {annee: cad_pour_1_usd}. Vide si le CSV est introuvable —
    les appelants doivent gérer l'absence (pas de conversion possible)."""
    if _CHEMIN_TAUX_CHANGE_CSV.exists():
        try:
            df_taux = pd.read_csv(_CHEMIN_TAUX_CHANGE_CSV)
            return dict(zip(df_taux["annee"].astype(int), df_taux["cad_pour_1_usd"].astype(float)))
        except Exception:
            pass
    return {}


def taux_change() -> dict[int, float]:
    """Dict {annee: cad_pour_1_usd} — combien de CAD pour 1 USD, cette
    année-là. Vide si taux_change_cad_usd.csv est introuvable."""
    mtime = _mtime(str(_CHEMIN_TAUX_CHANGE_CSV)) if _CHEMIN_TAUX_CHANGE_CSV.exists() else 0.0
    return _charger_taux_change(mtime)


TAUX_CHANGE_DISPONIBLE = _CHEMIN_TAUX_CHANGE_CSV.exists()


def _devise_native(source: str) -> str:
    """'CAD' ou 'USD' — la partie DEVISE de UNITE_PAR_SOURCE, en ignorant
    un éventuel préfixe d'échelle ('milliers USD' pour BACI -> 'USD')."""
    return "CAD" if UNITE_PAR_SOURCE.get(source, "").upper().startswith("CAD") else "USD"


def libelle_unite(source: str, devise_cible: str | None) -> str:
    """Libellé d'unité à afficher — la devise NATIVE si aucune conversion
    demandée (devise_cible=None ou déjà la devise native), sinon la devise
    cible substituée dans le libellé (ex: 'milliers USD' -> 'milliers CAD'
    pour BACI converti en CAD — seule la devise change, pas l'échelle)."""
    natif = UNITE_PAR_SOURCE.get(source, "?")
    natif_devise = _devise_native(source)
    if not devise_cible or devise_cible == natif_devise:
        return natif
    return natif.replace(natif_devise, devise_cible)


def convertir_devise(df: pd.DataFrame, devise_cible: str) -> pd.DataFrame:
    """Convertit la colonne 'valeur' vers devise_cible ('CAD' ou 'USD'),
    par ligne — chaque ligne utilise SA PROPRE année (colonne 'annee')
    pour choisir le bon taux, pas un taux unique appliqué à tout le
    DataFrame (les lignes peuvent couvrir plusieurs années).

    Logique (cad_pour_1_usd = combien de CAD pour 1 USD, cette année) :
      source native USD, cible CAD : valeur * cad_pour_1_usd
      source native CAD, cible USD : valeur / cad_pour_1_usd
      déjà dans la devise cible : valeur inchangée

    'milliers USD' (BACI) : seule la devise est convertie, PAS l'échelle —
    BACI reste en milliers après conversion (milliers CAD plutôt que
    milliers USD). Convertir l'échelle serait un choix différent
    (afficher en dollars pleins plutôt qu'en milliers), pas demandé ici.

    Si le taux de l'année d'une ligne est introuvable dans le CSV, cette
    ligne n'est PAS convertie (valeur laissée dans sa devise native) —
    jamais de valeur silencieusement fausse faute de taux disponible.
    Colonne 'devise_affichee' ajoutée pour que l'UI puisse distinguer les
    lignes réellement converties de celles restées dans leur devise
    native faute de taux.
    """
    if df.empty or devise_cible not in ("CAD", "USD") or "source" not in df.columns:
        return df

    df = df.copy()
    taux_par_annee = taux_change()

    devise_native = df["source"].map(_devise_native)
    taux = df["annee"].map(taux_par_annee)  # NaN si année absente du CSV
    valeur = df["valeur"].astype(float)

    vers_cad = (devise_native == "USD") & (devise_cible == "CAD") & taux.notna()
    vers_usd = (devise_native == "CAD") & (devise_cible == "USD") & taux.notna()

    valeur_convertie = valeur.copy()
    valeur_convertie.loc[vers_cad] = valeur.loc[vers_cad] * taux.loc[vers_cad]
    valeur_convertie.loc[vers_usd] = valeur.loc[vers_usd] / taux.loc[vers_usd]
    df["valeur"] = valeur_convertie

    convertie = vers_cad | vers_usd
    deja_bonne_devise = devise_native == devise_cible
    df["devise_affichee"] = devise_native
    df.loc[convertie, "devise_affichee"] = devise_cible
    df.loc[~convertie & ~deja_bonne_devise, "devise_affichee"] = (
        devise_native[~convertie & ~deja_bonne_devise] + " (taux manquant, non converti)"
    )

    return df


# ═══════════════════════════════════════════════════════════════════════════
# CONFIGURATION DES "CÔTÉS" PAR SOURCE
# ═══════════════════════════════════════════════════════════════════════════
# Côté A = domestique (province/état canadien-américain fixe ou variable),
# Côté B = partenaire international. Types déterminés par la structure
# réelle de chaque source (documentée dans le changelog), pas par une
# heuristique de comptage — celle-ci ne fonctionnait que par coïncidence
# pour ISQ (seule source où le côté A a une valeur unique, Québec).
#
# Une source est "symétrique" (BACI) quand type_a == type_b : les deux
# côtés sont interchangeables (pays-à-pays), pas de notion de domestique.
CONFIG_COTES = {
    "ISQ":    {"type_a": {"PROVINCE"},    "type_b": {"PAYS", "ETAT_US"}},
    "CIMT":   {"type_a": {"PROVINCE_CA"}, "type_b": {"PAYS", "ETAT_US"}},
    "CENSUS": {"type_a": {"ETAT_US"},     "type_b": {"PAYS"}},
    "BACI":   {"type_a": {"PAYS"},        "type_b": {"PAYS"}},
}


def source_symetrique(source: str) -> bool:
    """True pour BACI (pays-à-pays, pas de côté domestique fixe)."""
    cfg = CONFIG_COTES.get(source, {})
    return bool(cfg) and cfg.get("type_a") == cfg.get("type_b")


@st.cache_data(show_spinner=False)
def _lister_entites_cote_impl(chemin: str, types_cherches: tuple[str, ...], _mtime_cle: float) -> list[tuple[str, str]]:
    con = _con()
    placeholders = ",".join("?" * len(types_cherches))
    df = con.execute(f"""
        WITH tous AS (
            SELECT origine AS code, type_ori AS type FROM read_parquet(?)
            UNION ALL
            SELECT destination AS code, type_dest AS type FROM read_parquet(?)
        )
        SELECT DISTINCT code, type FROM tous
        WHERE type IN ({placeholders})
        ORDER BY type, code
    """, [chemin, chemin, *types_cherches]).fetchdf()
    return list(df.itertuples(index=False, name=None))


def lister_entites_cote(source: str, cote: str, chemins: dict[str, str] | None = None) -> list[tuple[str, str]]:
    """Retourne les (code, type) présents pour le côté demandé ('a' ou 'b')
    de cette source, déterminés par CONFIG_COTES (type de colonne réel),
    pas par une heuristique. Exclut les codes marqués inactifs dans le
    référentiel géo. Mis en cache par (chemin, mtime, types cherchés)."""
    chemins = chemins or SOURCES_PARQUET
    chemin = chemins.get(source)
    cfg = CONFIG_COTES.get(source)
    if not chemin or not Path(chemin).exists() or not cfg:
        return []
    types_cherches = tuple(sorted(cfg[f"type_{cote.lower()}"]))
    entites = _lister_entites_cote_impl(chemin, types_cherches, _mtime(chemin))
    inactifs = codes_geo_inactifs()
    if inactifs:
        entites = [(c, t) for c, t in entites if c not in inactifs]
    return entites


TOUS_PARTENAIRES = "Tous les partenaires"
CATEGORIE_PAYS = "Pays"
CATEGORIE_ETATS = "États"
TOUS_PRODUITS = "🌐 TOUS LES PRODUITS (total, tous codes HS confondus)"


def extraire(
    sources: list[str],
    annees: list[int] | None = None,
    flux: list[str] | None = None,
    partenaires_a: list[str] | None = None,
    agreger_a: bool = False,
    partenaires_b: list[str] | None = None,
    agreger_b: bool = False,
    hs6_prefixes: list[str] | None = None,
    chemins: dict[str, str] | None = None,
) -> pd.DataFrame:
    """
    Extraction filtrée multi-sources. Retourne l'UNION des sources cochées,
    chacune gardant sa colonne `source` d'origine — aucune agrégation
    inter-source n'est faite ici (unités non harmonisées, voir module docstring).

    Deux "côtés" génériques (voir CONFIG_COTES) :
      - côté A = domestique (province/état) — origine pour DE/TE,
        destination pour TI. Fixe à une seule valeur pour ISQ (Québec),
        variable pour CIMT (provinces) et Census (états).
      - côté B = partenaire international — destination pour DE/TE,
        origine pour TI. Mélange pays/états pour ISQ/CIMT, pays
        uniquement pour Census.
      - Pour une source SYMÉTRIQUE (BACI, pays-à-pays) : côté A et côté B
        ne correspondent à aucun sens fixe — partenaires_a/partenaires_b
        filtrent alors sur la PAIRE (un code de chaque liste, peu importe
        quel côté physique) plutôt que sur une direction.

    partenaires_a / partenaires_b : listes de codes à filtrer sur le côté
        correspondant. Si un seul des deux est fourni pour une source
        symétrique, filtre large (l'un ou l'autre camp de la ligne).
    agreger_a / agreger_b : ignore la liste de codes du côté concerné et
        indique à regrouper() de sommer ce côté en une seule ligne "TOTAL"
        (le filtrage réel se fait dans regrouper(), pas ici — côté A n'a
        qu'un seul type possible par source, rien à restreindre en amont).
    hs6_prefixes : filtre par préfixe de code HS — la sommation au niveau
        du préfixe se fait dans regrouper(), pas ici.
    chemins : override des chemins par défaut (utile pour les tests, ou GCS)
    """
    chemins = chemins or SOURCES_PARQUET
    frames = []
    con = _con()

    for src in sources:
        if src not in chemins:
            continue
        path = chemins[src]
        if not Path(path).exists():
            continue  # source non disponible localement — ignorée silencieusement

        symetrique = source_symetrique(src)
        conditions = []
        params = []

        if annees:
            conditions.append(f"annee IN ({','.join('?' * len(annees))})")
            params.extend(annees)
        if flux:
            conditions.append(f"flux IN ({','.join('?' * len(flux))})")
            params.extend(flux)

        if symetrique:
            # BACI-like : pas de côté domestique fixe, filtre sur la PAIRE.
            if partenaires_a and partenaires_b:
                ph_a = ",".join("?" * len(partenaires_a))
                ph_b = ",".join("?" * len(partenaires_b))
                conditions.append(f"""
                    (
                        (origine IN ({ph_a}) AND destination IN ({ph_b}))
                        OR (origine IN ({ph_b}) AND destination IN ({ph_a}))
                    )
                """)
                params.extend(partenaires_a + partenaires_b + partenaires_b + partenaires_a)
            elif partenaires_a or partenaires_b:
                codes = partenaires_a or partenaires_b
                ph = ",".join("?" * len(codes))
                conditions.append(f"(origine IN ({ph}) OR destination IN ({ph}))")
                params.extend(codes + codes)
        else:
            # Sources directionnelles (ISQ/CIMT/Census) : côté A = origine
            # pour DE/TE, destination pour TI ; côté B = l'inverse.
            if not agreger_a and partenaires_a:
                ph = ",".join("?" * len(partenaires_a))
                conditions.append(f"""
                    (
                        (flux IN ('DE','TE') AND origine IN ({ph}))
                        OR (flux = 'TI' AND destination IN ({ph}))
                    )
                """)
                params.extend(partenaires_a + partenaires_a)
            if not agreger_b and partenaires_b:
                ph = ",".join("?" * len(partenaires_b))
                conditions.append(f"""
                    (
                        (flux IN ('DE','TE') AND destination IN ({ph}))
                        OR (flux = 'TI' AND origine IN ({ph}))
                    )
                """)
                params.extend(partenaires_b + partenaires_b)

        if hs6_prefixes:
            sous_conditions = " OR ".join(["hs6 LIKE ?"] * len(hs6_prefixes))
            conditions.append(f"({sous_conditions})")
            params.extend([f"{p}%" for p in hs6_prefixes])

        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        requete = f"SELECT * FROM read_parquet(?) {where}"

        df = con.execute(requete, [path] + params).fetchdf()
        if not df.empty:
            frames.append(df)

    if not frames:
        return pd.DataFrame(columns=[
            "annee", "source", "flux", "origine", "type_ori",
            "destination", "type_dest", "hs6", "valeur",
        ])
    return pd.concat(frames, ignore_index=True)


def regrouper(
    df: pd.DataFrame,
    hs6_prefixes: list[str] | None = None,
    agreger_produits: bool = False,
    agreger_a: bool = False,
    agreger_b: bool = False,
) -> pd.DataFrame:
    """
    Somme le résultat d'extraire() au bon niveau d'agrégation — c'est ICI
    que la correction du bug SH4/SH2 se fait (extraire() ne fait QUE
    filtrer, jamais sommer, pour rester une fonction simple et prévisible).

    Niveau de regroupement des CODES HS :
      - agreger_produits=True        -> une seule ligne 'TOUS' (somme totale)
      - hs6_prefixes fourni           -> une ligne par préfixe saisi (ex: taper
                                          "8703" donne UNE ligne sommant tous
                                          les HS6 sous "8703", pas le détail)
      - ni l'un ni l'autre             -> pas de regroupement, détail HS6 complet
                                          (comportement par défaut, inchangé)

    Niveau de regroupement des CÔTÉS (A = domestique, B = partenaire) :
      - agreger_a=True  -> côté domestique sommé en 'TOTAL' (ex: Total Canada
                            pour CIMT — pas de risque de double comptage ici,
                            les provinces/états sont mutuellement exclusifs)
      - agreger_b=True  -> côté partenaire sommé en 'TOTAL', restreint aux
                            entités de type PAYS ET AUTRE (exclut UNIQUEMENT
                            les états ETAT_US, déjà comptés dans l'agrégat
                            pays — évite le double comptage). AUTRE (A1
                            Réimportations, A3 Indéterminé...) EST inclus :
                            ce sont de vraies valeurs commerciales qui ne
                            sont comptées nulle part ailleurs, contrairement
                            aux états — les exclure sous-estimerait le total
                            réel plutôt que d'éviter un double comptage.
      - sinon             -> pas de regroupement pour ce côté (comportement
                              par défaut, une ligne par entité)
    Les deux peuvent être combinés (ex: Total Canada ET Tous les
    partenaires en même temps).

    Si aucune agrégation n'est demandée, retourne df inchangé (identité).
    """
    if df.empty:
        return df

    df = df.copy()

    # ── Niveau HS ────────────────────────────────────────────────────────
    if agreger_produits:
        df["hs6"] = "TOUS"
    elif hs6_prefixes:
        # Assigne chaque ligne au préfixe saisi le plus SPÉCIFIQUE (le plus
        # long) qu'elle matche — permet de mélanger des préfixes de
        # longueurs différentes (ex: "8703,27") sans ambiguïté.
        prefixes_tries = sorted(hs6_prefixes, key=len, reverse=True)
        groupe = pd.Series(pd.NA, index=df.index, dtype="object")
        for prefixe in prefixes_tries:
            mask = groupe.isna() & df["hs6"].str.startswith(prefixe)
            groupe[mask] = prefixe
        df["hs6"] = groupe.fillna(df["hs6"])  # sécurité : ligne non matchée garde son hs6

    # ── Niveau côté A (domestique) ──────────────────────────────────────
    if agreger_a:
        est_de_te = df["flux"].isin(["DE", "TE"])
        df.loc[est_de_te, "origine"] = "TOTAL"
        df.loc[~est_de_te, "destination"] = "TOTAL"

    # ── Niveau côté B (partenaire) — filtré à PAYS + AUTRE (PAS ETAT_US,
    # pour éviter le double comptage avec les états déjà présents dans
    # l'agrégat pays -- ex: C9 États-Unis inclut déjà tous les SXX).
    # AUTRE (A1/A2/A3) est inclus depuis le 14 juillet 2026 -- exclu par
    # erreur avant ça, ce qui sous-estimait silencieusement "Total (tous
    # les pays)" du volume réel des réimportations et indéterminés.
    if agreger_b:
        est_de_te = df["flux"].isin(["DE", "TE"])
        types_inclus = ["PAYS", "AUTRE"]
        df = df[
            (est_de_te & df["type_dest"].isin(types_inclus))
            | (~est_de_te & df["type_ori"].isin(types_inclus))
        ].copy()
        df.loc[est_de_te, "destination"] = "TOTAL"
        df.loc[est_de_te, "type_dest"] = "PAYS"
        df.loc[~est_de_te, "origine"] = "TOTAL"
        df.loc[~est_de_te, "type_ori"] = "PAYS"

    # ── Sommation, seulement si une agrégation a effectivement été demandée
    if agreger_produits or hs6_prefixes or agreger_a or agreger_b:
        cles_groupe = ["annee", "source", "flux", "origine", "type_ori",
                        "destination", "type_dest", "hs6"]
        df = df.groupby(cles_groupe, as_index=False)["valeur"].sum()

    return df


# ═══════════════════════════════════════════════════════════════════════════
# CALCULS — appliqués sur le résultat déjà filtré, par groupe logique
# (source, flux, origine, destination, hs6) pour ne comparer que des séries
# homogènes entre elles.
# ═══════════════════════════════════════════════════════════════════════════

_CLES_GROUPE = ["source", "flux", "origine", "destination", "hs6"]


def ajouter_variation_annuelle(df: pd.DataFrame) -> pd.DataFrame:
    """Ajoute 'variation_pct' = % de variation vs l'année précédente,
    au sein de chaque série homogène (même source/flux/partenaire/produit)."""
    if df.empty:
        return df
    df = df.sort_values(_CLES_GROUPE + ["annee"]).copy()
    df["valeur_precedente"] = df.groupby(_CLES_GROUPE)["valeur"].shift(1)
    df["variation_pct"] = (
        (df["valeur"] - df["valeur_precedente"]) / df["valeur_precedente"] * 100
    ).round(2)
    return df.drop(columns=["valeur_precedente"])


def ajouter_cagr(df: pd.DataFrame, n_annees: int = 5) -> pd.DataFrame:
    """Ajoute 'cagr_Nans_pct' = taux de croissance annuel composé sur les
    N dernières années disponibles dans CHAQUE série (pas nécessairement
    calendaire — si une série n'a que 3 ans de données, le calcul se fait
    sur les 3 ans disponibles et n_annees_reel l'indique)."""
    if df.empty:
        return df

    def _cagr_serie(groupe: pd.DataFrame) -> pd.Series:
        g = groupe.sort_values("annee")
        g_fenetre = g.tail(n_annees + 1)  # N périodes de croissance = N+1 points
        if len(g_fenetre) < 2:
            return pd.Series({f"cagr_{n_annees}ans_pct": None, "n_annees_reel": len(g_fenetre) - 1 if len(g_fenetre) else 0})
        val_debut, val_fin = g_fenetre["valeur"].iloc[0], g_fenetre["valeur"].iloc[-1]
        n_periodes = len(g_fenetre) - 1
        if val_debut <= 0 or n_periodes == 0:
            cagr = None
        else:
            cagr = (round((((val_fin / val_debut) ** (1 / n_periodes)) - 1) * 100, 2))
        return pd.Series({f"cagr_{n_annees}ans_pct": cagr, "n_annees_reel": n_periodes})

    resultats = df.groupby(_CLES_GROUPE, group_keys=True).apply(_cagr_serie, include_groups=False)
    return df.merge(resultats.reset_index(), on=_CLES_GROUPE, how="left")


def ajouter_part_marche(df: pd.DataFrame) -> pd.DataFrame:
    """Ajoute 'part_marche_pct' = part de la ligne dans le total
    (source, flux, destination OU origine selon le sens, hs6, annee) —
    i.e. la part du partenaire dans le total du produit pour cette
    année/flux/source, PAS un total tous partenaires confondus mal défini."""
    if df.empty:
        return df
    df = df.copy()
    # Le "sujet" dont on mesure la part = le partenaire (l'autre bout que
    # l'entité fixe du flux — ex: pour un flux TE d'ISQ, le partenaire est
    # 'destination'; on utilise ici simplement les deux colonnes ensemble
    # comme identifiant de partenaire pour rester générique entre sources).
    cles_total = ["source", "flux", "hs6", "annee"]
    totaux = df.groupby(cles_total)["valeur"].transform("sum")
    df["part_marche_pct"] = (df["valeur"] / totaux * 100).round(2)
    return df


def ajouter_rang(df: pd.DataFrame) -> pd.DataFrame:
    """Ajoute 'rang' = position de la ligne (par valeur décroissante) au
    sein de (source, flux, hs6, annee) — ex: rang du partenaire pour ce
    produit cette année-là, dans la sélection actuelle uniquement (le rang
    n'est valide que sur les partenaires inclus dans l'extraction, pas
    nécessairement le rang mondial réel si la sélection est partielle)."""
    if df.empty:
        return df
    df = df.copy()
    df["rang"] = (
        df.groupby(["source", "flux", "hs6", "annee"])["valeur"]
        .rank(method="min", ascending=False)
        .astype(int)
    )
    return df


METRIQUES_DISPONIBLES = {
    "variation_annuelle": ("Variation annuelle (%)", ajouter_variation_annuelle),
    "cagr": ("Taux de croissance annuel composé (TCAC)", ajouter_cagr),
    # "part_marche" et "rang" retirées temporairement (juillet 2026) — leur
    # calcul actuel (ajouter_part_marche/ajouter_rang ci-dessus) compare
    # contre le total de la SÉLECTION affichée, pas contre le vrai total de
    # marché complet (tous les partenaires réels, peu importe le filtre) —
    # trompeur si l'utilisateur ne sélectionne pas explicitement "Tous les
    # partenaires". Les fonctions restent définies plus haut, prêtes à être
    # branchées sur un futur outil de rang dédié qui interroge le total
    # réel séparément du filtre d'affichage, plutôt que réexposées ici
    # telles quelles.
}


def appliquer_metriques(df: pd.DataFrame, cles_metriques: list[str], cagr_n_annees: int = 5) -> pd.DataFrame:
    """Applique les métriques cochées, dans un ordre fixe pour éviter les
    dépendances de colonnes entre calculs."""
    resultat = df
    for cle in ["variation_annuelle", "cagr", "part_marche", "rang"]:
        if cle in cles_metriques:
            _, fonction = METRIQUES_DISPONIBLES[cle]
            resultat = fonction(resultat, cagr_n_annees) if cle == "cagr" else fonction(resultat)
    return resultat


def appliquer_metriques_avec_recul(
    df: pd.DataFrame, cles_metriques: list[str], annee_min_selectionnee: int, cagr_n_annees: int = 5
) -> pd.DataFrame:
    """Comme appliquer_metriques(), mais gère le cas où `df` contient UNE
    année de plus AVANT `annee_min_selectionnee` (récupérée exprès pour
    permettre de calculer la variation annuelle de la toute première année
    sélectionnée, même si sa valeur de référence est hors de la plage
    choisie par l'utilisateur — ex: plage 2014-2025 mais donnée 2013
    disponible, la variation de 2014 doit pouvoir se calculer).

    La variation annuelle est calculée AVANT de retirer cette année de
    recul (elle a besoin d'elle), puis l'année de recul est retirée du
    résultat. Les AUTRES métriques (CAGR...) sont calculées ENSUITE, sur
    le résultat déjà retiré de l'année de recul — pour qu'elles restent
    calculées strictement sur la plage réellement sélectionnée, sans que
    l'année de recul ne vienne fausser leur fenêtre (ex: CAGR sur 5 ans
    ne doit pas silencieusement devenir un CAGR sur 6 ans à cause d'une
    année ajoutée seulement pour la variation)."""
    if df.empty:
        return df

    resultat = df
    if "variation_annuelle" in cles_metriques:
        resultat = ajouter_variation_annuelle(resultat)

    resultat = resultat[resultat["annee"] >= annee_min_selectionnee].copy()

    autres_cles = [c for c in cles_metriques if c != "variation_annuelle"]
    if autres_cles:
        resultat = appliquer_metriques(resultat, autres_cles, cagr_n_annees=cagr_n_annees)

    return resultat