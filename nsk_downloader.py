#!/usr/bin/env python3
"""Access freely available public-domain scans already published on digitalna.nsk.hr."""
from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import tempfile
import threading
import unicodedata
import webbrowser
from dataclasses import dataclass
from urllib.parse import parse_qs, urljoin, urlsplit

try:
    import img2pdf
    import pikepdf
    import requests
    from PIL import Image, ImageOps, UnidentifiedImageError
except ImportError as exc:
    message = (f"Missing Python package ({exc}).\n\nInstall the dependencies with\n"
               "python3 -m pip install requests Pillow img2pdf pikepdf")
    if __name__ == "__main__" and (sys.stdout is None or not sys.stdout.isatty()):
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("NSK Downloader", message)
    raise SystemExit(message) from exc

SITE = "https://digitalna.nsk.hr/"
APP = "NSK Downloader"
DEFAULT_DIR = Path.home() / "Downloads"
MIB = 1024 * 1024


class DownloadError(Exception):
    """A problem for which the interface can show a short explanation."""


class Cancelled(Exception):
    pass


def source_id(value):
    value = value.strip()
    if "://" in value:
        parts = urlsplit(value)
        if parts.hostname != "digitalna.nsk.hr" or parts.scheme not in ("https", "http"):
            raise ValueError("Paste a digitalna.nsk.hr link or enter the numeric ID.")
        value = parse_qs(parts.query).get("id", [""])[0]
    if not re.fullmatch(r"[0-9]{1,16}", value) or int(value) == 0:
        raise ValueError("Enter a numeric source ID, for example 852560.")
    return str(int(value))


def nsk_url(url):
    if not url:
        raise DownloadError("NSK did not supply an image address.")
    full = urljoin(SITE, url)
    parts = urlsplit(full)
    host = parts.hostname or ""
    if (parts.scheme not in ("https", "http") or not host.endswith(".nsk.hr")
            or parts.username is not None or parts.password is not None
            or parts.port not in (None, 443) or "\\" in full):
        raise DownloadError("The record points outside the NSK image service.")
    return parts._replace(scheme="https", fragment="").geturl()


def text_value(value):
    if isinstance(value, dict):
        for k in ("@value", "hr", "en", "none"):
            if k in value:
                return text_value(value[k])
        return text_value(list(value.values())[:1])
    if isinstance(value, list):
        return " • ".join(filter(None, (text_value(x) for x in value)))
    clean = re.sub(r"<[^>]*>", " ", str(value or ""))
    return " ".join(html.unescape(clean).split())


FIELD_NAMES = {
    "Autor": "Author", "Impresum": "Publication (Impresum)", "Materijalni opis": "Physical description",
    "Mjesto izdavanja": "Place of publication", "Mjesto tiskanja": "Place of printing",
    "Jezik": "Language", "Jezici": "Language", "Jezik građe": "Language",
    "Vrsta": "Type", "Vrsta građe": "Type", "Vrsta publikacije": "Type",
    "Prava": "Rights", "Pristup": "Access", "Zbirka": "Collection", "Projekt": "Project",
    "Signatura": "Shelfmark", "ID izvornika": "Original ID", "Napomena": "Notes",
    "Nakladnik": "Publisher", "Godina izdavanja": "Publication year", "Izvor": "Source",
}
FIELD_LABELS = {label.casefold(): en for hr, en in FIELD_NAMES.items() for label in (hr, en)}
OMIT_FIELDS = {
    "način izrade datoteke", "nacin izrade datoteke", "digitalizacija", "način digitalizacije",
    "digitization", "digitisation", "digitalization", "digitalisation",
}

# Offline Croatian and English language names from the system locale data.
# Keep these in the script so that the standalone version needs no extra package.
LANGUAGES = {
    'abhaski': 'Abkhazian', 'adangme': 'Adangme', 'adigejski': 'Adyghe', 'afarski': 'Afar',
    'afrihili': 'Afrihili', 'afrikaans': 'Afrikaans', 'aghem': 'Aghem', 'ainuski': 'Ainu',
    'ajmarski': 'Aymara', 'akadski': 'Akkadian', 'akanski': 'Akan', 'akoose': 'Akoose',
    'alabama': 'Alabama', 'albanski': 'Albanian', 'aleutski': 'Aleut',
    'algerian arabic': 'Algerian Arabic', 'amazigh': 'Amazigh',
    'american sign language': 'American Sign Language', 'amharski': 'Amharic', 'angika': 'Angika',
    'anii': 'Anii', 'ao naga': 'Ao Naga', 'apache, zapadno': 'Apache, Western',
    'aragonski': 'Aragonese', 'aramejski': 'Aramaic', 'araona': 'Araona', 'arapaho': 'Arapaho',
    'arapski': 'Arabic', 'arapski, najdi': 'Arabic, Najdi', 'aravački': 'Arawak',
    'armenski': 'Armenian', 'aromunski': 'Aromanian', 'arpitan': 'Arpitan', 'asamski': 'Assamese',
    'asturijski': 'Asturian', 'asu': 'Asu', 'atsam': 'Atsam', 'avarski': 'Avaric',
    'avestički': 'Avestan', 'awadhi': 'Awadhi', 'azerbajdžanski': 'Azerbaijani',
    'ačinski': 'Acehnese', 'ačoli': 'Acoli', 'badaga': 'Badaga', 'bafia': 'Bafia',
    'bafut': 'Bafut', 'bakhtiari': 'Bakhtiari', 'balijski': 'Balinese', 'bambara': 'Bambara',
    'bamunski': 'Bamun', 'bangla': 'Bangla', 'banjar': 'Banjar', 'basa': 'Basaa',
    'baskijski': 'Basque', 'batak toba': 'Batak Toba', 'bavarian': 'Bavarian',
    'baškirski': 'Bashkir', 'beja': 'Beja', 'belučki': 'Baluchi', 'bemba': 'Bemba', 'bena': 'Bena',
    'betawi': 'Betawi', 'bhojpuri': 'Bhojpuri', 'bikolski': 'Bikol', 'bini': 'Bini',
    'bishnupriya': 'Bishnupriya', 'bislama': 'Bislama', 'bjeloruski': 'Belarusian', 'blin': 'Blin',
    'blissovi simboli': 'Blissymbols', 'bodo': 'Bodo', 'bosanski': 'Bosnian', 'brahui': 'Brahui',
    'braj': 'Braj', 'bretonski': 'Breton', 'bugarski': 'Bulgarian', 'buginski': 'Buginese',
    'bulu': 'Bulu', 'burjatski': 'Buriat', 'burmanski': 'Burmese', 'caddo': 'Caddo',
    'capiznon': 'Capiznon', 'cayuga': 'Cayuga', 'cebuano': 'Cebuano',
    'central dusun': 'Central Dusun', 'central yupik': 'Central Yupik', 'chakma': 'Chakma',
    'chamorro': 'Chamorro', 'chiga': 'Chiga',
    'chimborazo highland quichua': 'Chimborazo Highland Quichua',
    'chinook žargon': 'Chinook Jargon', 'chipewyan': 'Chipewyan', 'chochenyo': 'Chochenyo',
    'choctaw': 'Choctaw', 'chuukese': 'Chuukese', 'cree': 'Cree', 'cvana': 'Tswana',
    'dakota jezik': 'Dakota', 'danski': 'Danish', 'dargwa': 'Dargwa', 'dazaga': 'Dazaga',
    'delavarski': 'Delaware', 'dinka': 'Dinka', 'divehi': 'Dhivehi', 'dogri': 'Dogri',
    'dogrib': 'Dogrib', 'donjolužički': 'Lower Sorbian', 'donjonjemački': 'Low German',
    'duala': 'Duala', 'dyula': 'Dyula', 'dzongkha': 'Dzongkha', 'efik': 'Efik',
    'egyptian arabic': 'Egyptian Arabic', 'ekajuk': 'Ekajuk', 'elamitski': 'Elamite',
    'embu': 'Embu', 'emilian': 'Emilian', 'engleski': 'English', 'esperanto': 'Esperanto',
    'estonski': 'Estonian', 'ewe': 'Ewe', 'ewondo': 'Ewondo', 'extremaduran': 'Extremaduran',
    'fang': 'Fang', 'fanti': 'Fanti', 'fenički': 'Phoenician', 'ferojski': 'Faroese',
    'fidžijski': 'Fijian', 'fiji hindi': 'Fiji Hindi', 'filipinski': 'Filipino',
    'finski': 'Finnish', 'frafra': 'Frafra', 'francuski': 'French', 'fula': 'Fula',
    'furlanski': 'Friulian', 'ga': 'Ga', 'gagauski': 'Gagauz', 'galicijski': 'Galician',
    'gan kineski': 'Gan Chinese', 'ganda': 'Ganda', 'gayo': 'Gayo', 'gbaya': 'Gbaya',
    'geez': 'Geez', 'gheg albanian': 'Gheg Albanian', 'ghomala': 'Ghomala', 'gilaki': 'Gilaki',
    'gilbertski': 'Gilbertese', 'gondi': 'Gondi', 'gornjolužički': 'Upper Sorbian',
    'gorontalo': 'Gorontalo', 'gotski': 'Gothic', 'grebo': 'Grebo', 'gruzijski': 'Georgian',
    'grčki': 'Greek', 'gudžaratski': 'Gujarati', 'gusii': 'Gusii', 'gvaranski': 'Guarani',
    'gwich’in': 'Gwichʼin', 'haidi': 'Haida', 'haićanski kreolski': 'Haitian Creole',
    'hakka kineski': 'Hakka Chinese', 'haryanvi': 'Haryanvi', 'hausa': 'Hausa',
    'havajski': 'Hawaiian', 'hebrejski': 'Hebrew', 'herero': 'Herero', 'hetitski': 'Hittite',
    'hiligaynonski': 'Hiligaynon', 'hindski': 'Hindi', 'hiri motu': 'Hiri Motu', 'hmong': 'Hmong',
    'hrvatski': 'Croatian', 'hupa': 'Hupa', 'iban': 'Iban', 'ibibio': 'Ibibio', 'ido': 'Ido',
    'igbo': 'Igbo', 'iloko': 'Iloko', 'inari sámi': 'Inari Sami', 'indonezijski': 'Indonesian',
    'ingrian': 'Ingrian', 'ingušetski': 'Ingush', 'interligua': 'Interlingue',
    'interlingua': 'Interlingua', 'inuktitut': 'Inuktitut', 'inupiaq': 'Inupiaq', 'irski': 'Irish',
    'iskonawa': 'Iskonawa', 'islandski': 'Icelandic', 'istočnofrizijski': 'Eastern Frisian',
    'jakutski': 'Sakha', 'jamaican creole english': 'Jamaican Creole English',
    'japanski': 'Japanese', 'japski': 'Yapese', 'javanski': 'Javanese', 'jidiš': 'Yiddish',
    'jola-fonyi': 'Jola-Fonyi', 'jorupski': 'Yoruba', 'judejsko-arapski': 'Judeo-Arabic',
    'judejsko-perzijski': 'Judeo-Persian', 'jutish': 'Jutish', 'južni altai': 'Southern Altai',
    'južni ndebele': 'South Ndebele', 'južni sámi': 'South Sámi',
    'južnokurdski': 'Southern Kurdish', 'kabardinski': 'Kabardian', 'kabilski': 'Kabyle',
    'kaingang': 'Kaingang', 'kaje': 'Jju', 'kajunski francuski': 'Cajun French', 'kako': 'Kako',
    'kalaallisut': 'Kalaallisut', 'kalenjin': 'Kalenjin', 'kalmyk': 'Kalmyk', 'kamba': 'Kamba',
    'kanembu': 'Kanembu', 'kangri': 'Kangri', 'kantonski': 'Cantonese', 'kanuri': 'Kanuri',
    'kara-kalpak': 'Kara-Kalpak', 'karachay-balkar': 'Karachay-Balkar', 'karelijski': 'Karelian',
    'karipski': 'Carib', 'karnatački': 'Kannada', 'katalonski': 'Catalan', 'kawi': 'Kawi',
    'kazaški': 'Kazakh', 'kačinski': 'Kachin', 'kašmirski': 'Kashmiri', 'kašupski': 'Kashubian',
    'kelnski': 'Colognian', 'kenyang': 'Kenyang', 'kečuanski': 'Quechua', 'khasi': 'Khasi',
    'khotanese': 'Khotanese', 'khowar': 'Khowar', 'kikuyu': 'Kikuyu', 'kildin sámi': 'Kildin Sámi',
    'kimbundu': 'Kimbundu', 'kinaray-a': 'Kinaray-a', 'kineski': 'Chinese',
    'kinyarwanda': 'Kinyarwanda', 'kirgiski': 'Kyrgyz', 'kirmanjki': 'Kirmanjki',
    'kiče': 'Kʼicheʼ', 'klasični newari': 'Classical Newari',
    'klasični sirski': 'Classical Syriac', 'klingonski': 'Klingon', 'kmerski': 'Khmer',
    'kom': 'Kom', 'komi': 'Komi', 'komi-permski': 'Komi-Permyak', 'komorski': 'Comorian',
    'kongo': 'Kongo', 'konkani': 'Konkani', 'koptski': 'Coptic', 'korejski': 'Korean',
    'kornski': 'Cornish', 'koro': 'Koro', 'korzički': 'Corsican', 'kotava': 'Kotava',
    'koyra chiini': 'Koyra Chiini', 'koyraboro senni': 'Koyraboro Senni', 'kpelle': 'Kpelle',
    'krimski turski': 'Crimean Tatar', 'krio': 'Krio', 'kuanyama': 'Kuanyama', 'kumyk': 'Kumyk',
    'kurdski': 'Kurdish', 'kurdski, sorani': 'Kurdish, Sorani', 'kuruški': 'Kurukh',
    'kutenai': 'Kutenai', 'kuvi': 'Kuvi', 'kwasio': 'Kwasio', 'ladino': 'Ladino',
    'lahnda': 'Western Panjabi', 'lakota': 'Lakota', 'lamba': 'Lamba', 'langi': 'Langi',
    'laoski': 'Lao', 'latgalian': 'Latgalian', 'latinski': 'Latin', 'latvijski': 'Latvian',
    'laz': 'Laz', 'lezgiški': 'Lezghian', 'ligurski': 'Ligurian', 'limburški': 'Limburgish',
    'lingala': 'Lingala', 'lingua franca nova': 'Lingua Franca Nova', 'litavski': 'Lithuanian',
    'literary chinese': 'Literary Chinese', 'livonian': 'Livonian', 'lojban': 'Lojban',
    'lombardski': 'Lombard', 'lower silesian': 'Lower Silesian', 'lozi': 'Lozi',
    'luba-katanga': 'Luba-Katanga', 'luba-lulua': 'Luba-Lulua', 'luiseno': 'Luiseno',
    'luksemburški': 'Luxembourgish', 'lule sámi': 'Lule Sami', 'lunda': 'Lunda', 'luo': 'Luo',
    'lushai': 'Mizo', 'lushootseed': 'Lushootseed', 'luyia': 'Luyia', 'maba': 'Maba',
    'machame': 'Machame', 'madurski': 'Madurese', 'mafa': 'Mafa', 'magahi': 'Magahi',
    'maguindanaon': 'Maguindanaon', 'main-franconian': 'Main-Franconian', 'maithili': 'Maithili',
    'makasar': 'Makasar', 'makedonski': 'Macedonian', 'makhuwa': 'Makhuwa',
    'makhuwa-meetto': 'Makhuwa-Meetto', 'makonde': 'Makonde', 'malajalamski': 'Malayalam',
    'malajski': 'Malay', 'malgaški': 'Malagasy', 'malteški': 'Maltese', 'mandar': 'Mandar',
    'mandejski': 'Mandaic', 'mandingo': 'Mandingo', 'mandžurski': 'Manchu',
    'manipurski': 'Manipuri', 'manski': 'Manx', 'maorski': 'Māori', 'mapuche': 'Mapuche',
    'marathski': 'Marathi', 'marijski': 'Mari', 'marwari': 'Marwari', 'maršalski': 'Marshallese',
    'masajski': 'Masai', 'mauricijski kreolski': 'Morisyen', 'mazanderanski': 'Mazanderani',
    'mađarski': 'Hungarian', 'medumba': 'Medumba', 'mende': 'Mende', 'mentawai': 'Mentawai',
    'meru': 'Meru', 'meta’': 'Metaʼ', 'micmac': 'Mi’kmaw', 'min nan kineski': 'Min Nan Chinese',
    'minangkabau': 'Minangkabau', 'mingrelian': 'Mingrelian', 'mirandski': 'Mirandese',
    'mohok': 'Mohawk', 'moksha': 'Moksha', 'mongo': 'Mongo', 'mongolski': 'Mongolian',
    'mordvinski': 'Erzya', 'moroccan arabic': 'Moroccan Arabic', 'mossi': 'Mossi',
    'močvarni cree': 'Swampy Cree', 'mundang': 'Mundang', 'muslim tat': 'Muslim Tat',
    'mvskoke': 'Mvskoke', 'myene': 'Myene', 'nama': 'Nama', 'napolitanski': 'Neapolitan',
    'naurski': 'Kosraean', 'nauru': 'Nauru', 'navajo': 'Navajo', 'ndonga': 'Ndonga',
    'nepalski': 'Nepali', 'newari': 'Newari', 'nez perce': 'Nez Perce', 'ngambay': 'Ngambay',
    'ngiemboon': 'Ngiemboon', 'ngomba': 'Ngomba', 'nheengatu': 'Nheengatu', 'nias': 'Nias',
    'nigerijski pidžin': 'Nigerian Pidgin', 'niujski': 'Niuean', 'nizozemski': 'Dutch',
    'njandža': 'Nyanja', 'njemački': 'German', 'nogajski': 'Nogai', 'norveški': 'Norwegian',
    'norveški bokmål': 'Norwegian Bokmål', 'norveški nynorsk': 'Norwegian Nynorsk',
    'novial': 'Novial', 'nuerski': 'Nuer', 'nyamwezi': 'Nyamwezi', 'nyankole': 'Nyankole',
    'nyasa tonga': 'Nyasa Tonga', 'nyoro': 'Nyoro', 'nzima': 'Nzima', 'n’ko': 'N’Ko',
    'ojibwa': 'Ojibwa', 'okcitanski': 'Occitan', 'old turkish': 'Old Turkish',
    'old uighur': 'Old Uighur', 'orijski': 'Odia', 'oromski': 'Oromo', 'osage': 'Osage',
    'osetski': 'Ossetic', 'pahlavi': 'Pahlavi', 'palatine german': 'Palatine German',
    'palauanski': 'Palauan', 'pali': 'Pali', 'pampanga': 'Pampanga', 'pandžapski': 'Punjabi',
    'pangasinan': 'Pangasinan', 'papiamento': 'Papiamento', 'paštunski': 'Pashto',
    'pennsylvania german': 'Pennsylvania German', 'perzijski': 'Persian', 'picard': 'Picard',
    'piedmontese': 'Piedmontese', 'pite sámi': 'Pite Sámi', 'plautdietsch': 'Plautdietsch',
    'pohnpeian': 'Pohnpeian', 'poljski': 'Polish', 'pontic': 'Pontic', 'portugalski': 'Portuguese',
    'pruski': 'Prussian', 'rajasthani': 'Rajasthani', 'rapa nui': 'Rapanui',
    'rarotonški': 'Rarotongan', 'rejang': 'Rejang', 'retoromanski': 'Romansh',
    'riffian': 'Riffian', 'rohindža': 'Rohingya', 'romagnol': 'Romagnol', 'rombo': 'Rombo',
    'romski': 'Romany', 'rotuman': 'Rotuman', 'roviana': 'Roviana', 'rumunjski': 'Romanian',
    'rundi': 'Rundi', 'ruski': 'Russian', 'rusyn': 'Rusyn', 'rwa': 'Rwa', 'saho': 'Saho',
    'samarijanski aramejski': 'Samaritan Aramaic', 'samburu': 'Samburu', 'samoanski': 'Samoan',
    'samogitian': 'Samogitian', 'sandawe': 'Sandawe', 'sango': 'Sango', 'sangu': 'Sangu',
    'sanskrtski': 'Sanskrit', 'santalski': 'Santali', 'sardski': 'Sardinian', 'sasak': 'Sasak',
    'sassarese sardinian': 'Sassarese Sardinian', 'saterland frisian': 'Saterland Frisian',
    'saurashtra': 'Saurashtra', 'selayar': 'Selayar', 'selkupski': 'Selkup', 'sena': 'Sena',
    'seneca': 'Seneca', 'serer': 'Serer', 'seri': 'Seri', 'sesotski': 'Southern Sotho',
    'shambala': 'Shambala', 'shan': 'Shan', 'shipibo-konibo': 'Shipibo-Konibo', 'shona': 'Shona',
    'sichuan ji': 'Liangshan Yi', 'sicilijski': 'Sicilian', 'sidamo': 'Sidamo',
    'siksika': 'Siksiká', 'sindski': 'Sindhi', 'sinhaleški': 'Sinhala', 'sirijski': 'Assyrian',
    'sjeverni ndebele': 'North Ndebele', 'sjeverni sotski': 'Northern Sotho',
    'sjeverni sámi': 'North Sámi', 'sjevernofrizijski': 'Northern Frisian',
    'sjevernolurski': 'Northern Luri', 'skolt sámi': 'Skolt Sami', 'slave': 'Slave',
    'slovački': 'Slovak', 'slovenski': 'Slovenian', 'soga': 'Soga', 'sogdien': 'Sogdien',
    'somalski': 'Somali', 'soninke': 'Soninke', 'sranan tongo': 'Sranan Tongo',
    'srednjoengleski': 'Middle English', 'srednjofrancuski': 'Middle French',
    'srednjogornjonjemački': 'Middle High German', 'srednjoirski': 'Middle Irish',
    'srednjonizozemski': 'Middle Dutch', 'srpski': 'Serbian',
    'standardni marokanski tamašek': 'Tamazight, Standard Moroccan',
    'staroegipatski': 'Ancient Egyptian', 'staroengleski': 'Old English',
    'starofrancuski': 'Old French', 'starogrčki': 'Ancient Greek', 'staroirski': 'Old Irish',
    'staronorveški': 'Old Norse', 'staroperzijski': 'Old Persian',
    'staroprovansalski': 'Old Provençal', 'starovisokonjemački': 'Old High German',
    'sukuma': 'Sukuma', 'sumerski': 'Sumerian', 'sundanski': 'Sundanese', 'susu': 'Susu',
    'svahili': 'Swahili', 'svati': 'Swati', 'tachelhit': 'Tachelhit', 'tadžički': 'Tajik',
    'tahićanski': 'Tahitian', 'taita': 'Taita', 'tajlandski': 'Thai', 'talijanski': 'Italian',
    'talysh': 'Talysh', 'tamašek (srednji atlas)': 'Central Atlas Tamazight',
    'tamašečki': 'Tamashek', 'tamilski': 'Tamil', 'taroko': 'Taroko', 'tasawaq': 'Tasawaq',
    'tatarski': 'Tatar', 'teluški': 'Telugu', 'temne': 'Timne', 'tereno': 'Tereno', 'teso': 'Teso',
    'tetum': 'Tetum', 'tibetski': 'Tibetan', 'tigrinja': 'Tigrinya', 'tigriški': 'Tigre',
    'tlingit': 'Tlingit', 'tok pisin': 'Tok Pisin', 'tokelaunski': 'Tokelau',
    'toki pona': 'Toki Pona', 'tonganski': 'Tongan', 'tornedalen finnish': 'Tornedalen Finnish',
    'tsakhur': 'Tsakhur', 'tsakonian': 'Tsakonian', 'tsimshian': 'Tsimshian', 'tsonga': 'Tsonga',
    'tulu': 'Tulu', 'tumbuka': 'Tumbuka', 'tunisian arabic': 'Tunisian Arabic',
    'turkmenski': 'Turkmen', 'turoyo': 'Turoyo', 'turski': 'Turkish',
    'turski - otomanski': 'Ottoman Turkish', 'tuvaluanski': 'Tuvalu', 'tuvinski': 'Tuvinian',
    'twi': 'Twi', 'tyap': 'Tyap', 'udmurtski': 'Udmurt', 'ugaritski': 'Ugaritic',
    'ujgurski': 'Uyghur', 'ukrajinski': 'Ukrainian', 'umbundu': 'Umbundu', 'ume sámi': 'Ume Sámi',
    'urdski': 'Urdu', 'uzbečki': 'Uzbek', 'vai': 'Vai', 'valonski': 'Walloon', 'velški': 'Welsh',
    'venda': 'Venda', 'venecijanski': 'Venetian', 'veps': 'Veps', 'vijetnamski': 'Vietnamese',
    'volapük': 'Volapük', 'volof': 'Wolof', 'votski': 'Votic', 'vunjo': 'Vunjo', 'võro': 'Võro',
    'walamo': 'Wolaytta', 'walserski': 'Walser', 'wancho': 'Wancho', 'waray': 'Waray',
    'warlpiri': 'Warlpiri', 'washo': 'Washo', 'wayuu': 'Wayuu', 'western mari': 'Western Mari',
    'wixárika': 'Wixárika', 'wolastoqey': 'Wolastoqey', 'wu kineski': 'Shanghainese',
    'xhosa': 'Xhosa', 'xiang kineski': 'Xiang Chinese', 'yangben': 'Yangben', 'yemba': 'Yemba',
    'zapadnobaludžijski': 'Western Balochi', 'zapadnoflamanski': 'West Flemish',
    'zapadnofrizijski': 'Western Frisian', 'zapotečki': 'Zapotec', 'zarma': 'Zarma',
    'zazaki': 'Zaza', 'zeelandic': 'Zeelandic', 'zelenortski': 'Kabuverdianu', 'zenaga': 'Zenaga',
    'zhuang': 'Zhuang', 'zoroastrian dari': 'Zoroastrian Dari', 'zulu': 'Zulu', 'zuni': 'Zuni',
    'čadski arapski': 'Chadian Arabic', 'čagatajski': 'Chagatai', 'čejenski': 'Cheyenne',
    'čerokijski': 'Cherokee', 'čečenski': 'Chechen', 'češki': 'Czech', 'čibča': 'Chibcha',
    'čikaso': 'Chickasaw', 'čuvaški': 'Chuvash', 'škotski': 'Scots',
    'škotski gaelski': 'Scottish Gaelic', 'šleski': 'Silesian', 'španjolski': 'Spanish',
    'švedski': 'Swedish', 'švicarski njemački': 'Swiss German',
    "crkvenoslavenski": "Church Slavonic", "staroslavenski": "Old Church Slavonic",
    "starocrkvenoslavenski": "Old Church Slavonic", "grčki, stari": "Ancient Greek",
    "grčki, moderni": "Modern Greek", "novogrčki": "Modern Greek",
    "hrvatskosrpski": "Serbo-Croatian", "srpskohrvatski": "Serbo-Croatian",
    "srpsko-hrvatski": "Serbo-Croatian", "hrvatsko-srpski": "Serbo-Croatian",
    "višejezično": "Multiple languages", "više jezika": "Multiple languages",
    "bez jezičnog sadržaja": "No linguistic content", "bez teksta": "No text",
    "neodređen": "Undetermined", "neodređeni": "Undetermined",
    "nepoznat": "Unknown", "nepoznati jezik": "Unknown language",
    "hrv": "Croatian", "eng": "English", "ger": "German", "deu": "German",
    "lat": "Latin", "ita": "Italian", "fre": "French", "fra": "French",
    "spa": "Spanish", "por": "Portuguese", "srp": "Serbian", "slv": "Slovenian",
    "zxx": "No linguistic content", "mul": "Multiple languages", "und": "Undetermined",
}
TERMS = {
    "Language": LANGUAGES,
    "Rights": {
        "javno dobro": "Public domain", "javna domena": "Public domain",
        "zaštićeno autorskim pravom": "In copyright",
        "sva prava pridržana": "All rights reserved",
    },
    "Access": {
        "slobodan pristup": "Free access", "otvoreni pristup": "Open access",
        "otvoren pristup": "Open access", "ograničen pristup": "Restricted access",
        "ograničeni pristup": "Restricted access", "zatvoren pristup": "Closed access",
    },
    "Type": {
        "glazbena građa": "musical material", "muzikalije": "music",
        "tiskane note": "printed music", "notni tisak": "printed music",
        "rukopisne note": "manuscript music", "note u rukopisu": "manuscript music",
        "glazbeni rukopis": "music manuscript", "glazbeni rukopisi": "music manuscripts",
        "notna građa": "notated music", "note": "sheet music",
        "partitura": "score", "partiture": "scores", "dionice": "parts",
        "klavirski izvadak": "piano reduction", "libreto": "libretto",
        "zvučna građa": "sound material", "zvučna snimka": "sound recording",
        "zvučne snimke": "sound recordings", "gramofonska ploča": "phonograph record",
        "zvučni zapis": "sound recording", "audiovizualna građa": "audiovisual material",
        "knjiga": "book", "knjige": "books", "tiskana knjiga": "printed book",
        "stara knjiga": "early printed book", "rukopis": "manuscript", "rukopisi": "manuscripts",
        "tekstualna građa": "textual material", "tiskana građa": "printed material",
        "rukopisna građa": "manuscript material", "tekst": "text", "pismo": "letter",
        "članak": "article", "rad u zborniku": "paper in a collected volume", "novine": "newspaper",
        "časopis": "journal", "časopisi": "journals", "serijska publikacija": "serial",
        "serijske publikacije": "serials", "periodika": "periodicals", "zbornik": "collected papers",
        "slikovna građa": "pictorial material", "grafička građa": "graphic material",
        "grafika": "print", "crtež": "drawing", "slika": "image", "fotografija": "photograph",
        "razglednica": "postcard", "razglednice": "postcards", "plakat": "poster",
        "letak": "leaflet", "sitni tisak": "ephemera", "kartografska građa": "cartographic material",
        "karta": "map", "zemljopisna karta": "map", "atlas": "atlas", "plan": "plan",
        "videozapis": "video recording", "film": "film", "elektronička građa": "electronic material",
    },
}


def translated_value(field, value):
    """Translate controlled terms only, retaining the original order and separators."""
    vocabulary = TERMS.get(field)
    if not vocabulary:
        return value

    def lookup(part):
        key = unicodedata.normalize("NFC", part).casefold().rstrip(".")
        if field == "Language":
            key = key.removesuffix(" jezik")
        return vocabulary.get(key)

    # Some language names include a comma, so look up the whole term first.
    def translate_part(part):
        match = lookup(part)
        if match:
            return match
        if field in ("Language", "Type") and "," in part:
            return ", ".join(lookup(s) or s for s in re.split(r"\s*,\s*", part))
        return part

    parts = re.split(r"(\s*[•·;|/]\s*)", value)
    return "".join(translate_part(p) if i % 2 == 0 else p for i, p in enumerate(parts))


def catalogue_fields(rows):
    """Use one representation for the window, copied details and console."""
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        label = text_value(row.get("label")).rstrip(":").strip()
        key = unicodedata.normalize("NFC", label).casefold()
        if key in OMIT_FIELDS:
            continue
        field = FIELD_LABELS.get(key, label)
        raw = row.get("value")
        value = text_value(raw)
        output = translated_value(field, value)
        if field in TERMS and isinstance(raw, dict) and raw.get("en") and output == value:
            output = text_value(raw["en"])
        yield field, output


def identifier(obj):
    if isinstance(obj, str):
        return obj
    if isinstance(obj, list):
        return identifier(obj[0]) if obj else ""
    if isinstance(obj, dict):
        return obj.get("@id") or obj.get("id") or ""
    return ""


def size_of(obj):
    try:
        w, h = int(obj["width"]), int(obj["height"])
        # The catalogue uses 100 x 100 (and sometimes 1 x 1) as placeholders.
        if w > 0 and h > 0 and max(w, h) > 100:
            return w, h
    except (ValueError, KeyError, TypeError):
        pass
    return None


@dataclass(frozen=True)
class Page:
    service: str
    image: str
    fallback_size: tuple | None
    thumbnail: str = ""


@dataclass(frozen=True)
class Record:
    number: str
    title: str
    metadata: tuple
    pages: tuple
    problem: str = ""

    @property
    def author(self):
        return next((v for k, v in self.metadata if k.casefold() in
                     ("autor", "author", "skladatelj", "creator")), "")

    def details(self):
        lines = [self.title, *(f"{key}: {value}" for key, value in self.metadata), self.url]
        return "\n".join(lines)

    @property
    def url(self):
        return SITE + "?pr=i&id=" + self.number


def parse_manifest(number, data):
    if not isinstance(data, dict) or not any(k in data for k in ("label", "metadata", "sequences")):
        raise DownloadError("No NSK record found. Check the source ID.")
    title = text_value(data.get("label")) or f"NSK {number}"
    metadata = tuple(catalogue_fields(data.get("metadata")))
    sequences = data.get("sequences") or []
    canvases = (sequences[0].get("canvases") if sequences else data.get("items")) or []
    pages = []
    problem = ""
    if not canvases:
        problem = "This record has no public page scans. Try the ID of an individual volume."
    for index, canvas in enumerate(canvases, 1):
        try:
            if "images" in canvas:
                body = canvas["images"][0]["resource"]
            else:
                body = canvas["items"][0]["items"][0]["body"]
            if isinstance(body, list):
                body = body[0]
            service = identifier(body.get("service"))
            image = identifier(body)
            if not (service or image):
                raise KeyError("image")
            pages.append(Page(service, image, size_of(body) or size_of(canvas),
                              identifier(canvas.get("thumbnail"))))
        except (KeyError, TypeError, IndexError, AttributeError):
            problem = f"Scan {index} has no usable image. Stopped to avoid missing pages."
            pages.clear()
            break
    return Record(number, title, metadata, tuple(pages), problem)


def check(stop):
    if stop.is_set():
        raise Cancelled()


def verify_jpeg(content, expected):
    try:
        if not content.startswith(b"\xff\xd8") or not content.rstrip(b"\x00\r\n\t ").endswith(b"\xff\xd9"):
            raise DownloadError("The server returned an incomplete or invalid JPEG.")
        with Image.open(io.BytesIO(content)) as im:
            if im.format != "JPEG":
                raise DownloadError("NSK did not return a JPEG.")
            if im.size != expected:
                raise DownloadError(f"Received {im.width} × {im.height} pixels, "
                                    f"expected {expected[0]} × {expected[1]}.")
            im.load()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise DownloadError(f"Cannot read the JPEG. {exc}") from exc


class NSK:
    """One sequential HTTP session per worker. No browser or user cookies needed."""

    def __init__(self, number, stop, update=lambda msg: None):
        self.number = source_id(number)
        self.stop = stop
        self.update = update
        self.http = requests.Session()
        self.http.headers.update({"User-Agent": "NSK-Downloader/1.1.0 (Python; IIIF viewer)",
                                  "Referer": SITE + "?pr=iiif.v.a&id=" + self.number})

    def close(self):
        self.http.close()

    def fetch(self, url, kind="json", expected=None):
        url = nsk_url(url)
        limit = {"json": 64, "preview": 12, "jpeg": 256}[kind] * MIB
        for attempt in range(4):
            check(self.stop)
            delay = 2 ** (attempt + 1)
            try:
                for _ in range(5):
                    with self.http.get(url, stream=True, allow_redirects=False,
                                       timeout=(15, 150 if kind == "jpeg" else 40)) as r:
                        if r.is_redirect:
                            url = nsk_url(urljoin(url, r.headers["Location"]))
                            continue
                        if r.status_code in (408, 429, 500, 502, 503, 504):
                            retry = r.headers.get("Retry-After", "")
                            if retry.isdecimal():
                                delay = max(delay, int(retry))
                            raise requests.RequestException(f"NSK returned HTTP {r.status_code}")
                        if r.status_code in (401, 403):
                            raise DownloadError("NSK denied access to this resource.")
                        if r.status_code == 404:
                            raise DownloadError("NSK could not find this record or page (404).")
                        if r.status_code != 200:
                            raise DownloadError(f"NSK returned HTTP {r.status_code}.")
                        buffer = bytearray()
                        for block in r.iter_content(64 * 1024):
                            check(self.stop)
                            buffer.extend(block)
                            if len(buffer) > limit:
                                raise DownloadError("Unexpectedly large response from NSK.")
                        content = bytes(buffer)
                        if kind == "json":
                            return json.loads(content.decode("utf-8-sig"))
                        if kind == "jpeg":
                            try:
                                verify_jpeg(content, expected)
                            except DownloadError as exc:
                                raise requests.RequestException(str(exc)) from exc
                        return content
                raise DownloadError("Too many redirects from NSK.")
            except requests.exceptions.SSLError as exc:
                raise DownloadError("Could not verify NSK’s TLS certificate. Check your network and certificates.") from exc
            except (requests.RequestException, ValueError) as exc:
                if isinstance(exc, ValueError):
                    reason = "The response was not a valid NSK record. Check the ID."
                elif isinstance(exc, requests.ConnectionError):
                    reason = "Could not connect to digitalna.nsk.hr. Check your connection."
                else:
                    reason = str(exc)
                if attempt == 3 or delay > 90:
                    raise DownloadError(reason) from exc
                self.update(f"Retrying in {delay} seconds…  {reason}")
                if self.stop.wait(delay):
                    raise Cancelled()

    def record(self):
        data = self.fetch(SITE + "api.php?pr=iiif&id=" + self.number)
        return parse_manifest(self.number, data)

    def image_info(self, page):
        if not page.service:
            if page.fallback_size and page.image:
                return nsk_url(page.image), page.fallback_size
            raise DownloadError("NSK supplied no full-size image service for this page.")
        # NSK uses two distinct query strings. 'iiif.s' publishes dimensions,
        # and the @id inside that response points to the 'iiif.i' image.
        info = self.fetch(page.service.rstrip("/") + "/info.json")
        if not isinstance(info, dict):
            raise DownloadError("Missing IIIF image information.")
        size = size_of(info) or page.fallback_size
        if not size:
            raise DownloadError("NSK did not report the full resolution of this scan.")
        base = identifier(info) or page.image or page.service
        version3 = "/image/3/" in str(info.get("@context", "")) or info.get("type") == "ImageService3"
        suffix = "/full/max/0/default.jpg" if version3 else "/full/full/0/default.jpg"
        return nsk_url(base.rstrip("/") + suffix), size

    def preview(self, page):
        if not page.thumbnail:
            return None
        data = self.fetch(page.thumbnail, "preview")
        with Image.open(io.BytesIO(data)) as image:
            image.thumbnail((380, 520), Image.Resampling.LANCZOS)
            return ImageOps.exif_transpose(image).convert("RGB")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def cache_dir():
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "org.nskdownloader.desktop"
    if os.name == "nt":
        return Path(os.getenv("LOCALAPPDATA", Path.home())) / "NSKDownloader" / "Cache"
    return Path(os.getenv("XDG_CACHE_HOME", Path.home() / ".cache")) / "nsk-downloader"


def publish(temporary, final):
    # Link the complete, closed file into place without replacing another file.
    try:
        os.link(temporary, final)
    except FileExistsError as exc:
        raise DownloadError(f"{final.name} already exists. Choose a different destination.") from exc
    except OSError:
        # Filesystems without hard links, e.g. some external drives.
        import shutil
        with open(temporary, "rb") as src, open(final, "xb") as dest:
            try:
                shutil.copyfileobj(src, dest, length=MIB)
            except BaseException:
                dest.close()
                final.unlink(missing_ok=True)
                raise


def put_jpeg(path, data):
    if path.is_symlink():
        raise DownloadError(f"Refusing to overwrite a link named {path.name}.")
    if path.exists():
        if path.read_bytes() == data:
            return
        raise DownloadError(f"{path.name} already contains different data. Choose another destination.")
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".part", delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_bytes(data)
        publish(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class Receipt:
    """Only hashes are kept outside the download folder, never scans or metadata."""
    def __init__(self, destination, cache):
        key = digest(os.fsencode(str(destination.resolve())))
        self.file = cache / (key + ".json")
        self.hashes = {}
        try:
            saved = json.loads(self.file.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                self.hashes = saved
        except (OSError, ValueError):
            pass

    def read(self, path, page):
        if path.is_symlink() or not path.is_file():
            return None
        key = self.hashes.get(path.name)
        if not isinstance(key, list) or len(key) != 3 or key[0] != (page.service or page.image):
            return None
        data = path.read_bytes()
        if digest(data) != key[1]:
            return None
        verify_jpeg(data, tuple(key[2]))
        return key[1]

    def remember(self, path, page, checksum, size):
        self.hashes[path.name] = [page.service or page.image, checksum, size]
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.file.parent, mode="w", delete=False) as f:
                json.dump(self.hashes, f)
            os.replace(f.name, self.file)
        except OSError:
            pass  # The cache is optional, e.g. when using a read-only home directory.


def write_pdf(record, sources, hashes, target, stop):
    """Check every raw PDF image stream before exposing the finished document."""
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False) as f:
        temp = Path(f.name)
    try:
        def layout(width, height, dpi):
            check(stop)
            return img2pdf.default_layout_fun(width, height, dpi)
        with temp.open("wb") as stream:
            img2pdf.convert(*sources, outputstream=stream, engine=img2pdf.Engine.pikepdf,
                            title=record.title, author=record.author or None,
                            subject=record.url, creator=APP, layout_fun=layout)
        with pikepdf.Pdf.open(temp) as pdf:
            if len(pdf.pages) != len(sources):
                raise DownloadError("Unexpected PDF page count.")
            for i, page in enumerate(pdf.pages):
                check(stop)
                images = list(page.images.values())
                if len(images) != 1 or digest(images[0].read_raw_bytes()) != hashes[i]:
                    raise DownloadError(f"PDF verification failed on scan {i + 1}.")
        check(stop)
        publish(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def download(client, record, parent, pdf=False, keep=False,
             progress=lambda done, total, msg: None, cache=None):
    if not record.pages:
        raise DownloadError(record.problem or "No scans available.")
    stop = client.stop
    check(stop)
    folder = Path(parent).expanduser() / source_id(record.number)
    if folder.is_symlink():
        raise DownloadError("The output folder is a symbolic link. Choose another destination.")
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (record.number + ".pdf")
    if pdf and (target.exists() or target.is_symlink()):
        raise DownloadError(f"{target.name} already exists. Move it or choose another folder to create a new PDF.")
    save_images = keep or not pdf
    receipt = Receipt(folder, cache or cache_dir())
    total = len(record.pages)
    digits = max(4, len(str(total)))
    paths, hashes = [], []
    with tempfile.TemporaryDirectory(prefix="nsk-scans-") as temp:
        for i, page in enumerate(record.pages, 1):
            check(stop)
            name = f"{i:0{digits}d}.jpg"
            path = folder / name
            progress(i-1, total, f"Checking scan {i} of {total}…")
            try:
                current = receipt.read(path, page)
                if not current:
                    url, size = client.image_info(page)
                    progress(i-1, total, f"Downloading scan {i} of {total}   ·   {size[0]:,} × {size[1]:,} px")
                    data = client.fetch(url, "jpeg", size)
                    check(stop)
                    current = digest(data)
                    if save_images:
                        put_jpeg(path, data)
                        receipt.remember(path, page, current, size)
                    else:
                        path = Path(temp) / name
                        path.write_bytes(data)
                    del data
                paths.append(path)
                hashes.append(current)
            except DownloadError as exc:
                raise DownloadError(f"Scan {i} of {total} — {exc}") from exc
            progress(i, total, f"Verified {i} of {total} scans")
        if pdf:
            check(stop)
            progress(total, total, f"Creating and verifying the {total}-page PDF…")
            write_pdf(record, paths, hashes, target, stop)
    return target if pdf else folder


def reveal(path):
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    elif os.name == "nt":
        os.startfile(str(path))
    else:
        subprocess.Popen(["xdg-open", str(path)])


def gui(initial="", parent=DEFAULT_DIR):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from PIL import ImageTk

    root = tk.Tk()
    root.title(APP)
    root.geometry("820x724")
    root.minsize(700, 635)
    bg, white, ink = "#f5f6f4", "#ffffff", "#192f32"
    muted, line, teal, deep = "#53686a", "#d4dedb", "#07695e", "#06564d"
    pale, tint, red = "#e8efeb", "#e2f2eb", "#a42c24"
    family = "Helvetica Neue" if sys.platform == "darwin" else ("Segoe UI" if os.name == "nt" else "DejaVu Sans")
    serif = "Georgia" if sys.platform == "darwin" or os.name == "nt" else "DejaVu Serif"
    root.configure(bg=bg)
    root.option_add("*tearOff", False)

    def font(n=14, bold=False):
        return (family, -n, "bold" if bold else "normal")

    def label(frame, text, size=14, color=ink, bold=False, **kw):
        return tk.Label(frame, text=text, font=font(size, bold), fg=color, bg=frame["bg"],
                        bd=0, padx=0, pady=0, **kw)

    def link(frame, text, command, size=13):
        b = label(frame, text, size, teal, True, cursor="hand2", takefocus=True)
        b.bind("<Button-1>", lambda e: command())
        b.bind("<Return>", lambda e: command())
        b.bind("<space>", lambda e: command())
        b.bind("<Enter>", lambda e: b.config(fg=deep, underline=0))
        b.bind("<Leave>", lambda e: b.config(fg=teal, underline=-1))
        return b

    def rounded(canvas, x, y, w, h, radius, fill, border):
        r = radius
        canvas.create_polygon(x+r,y, w-r,y, w,y, w,y+r, w,h-r, w,h, w-r,h,
                              x+r,h, x,h, x,h-r, x,y+r, x,y, smooth=True,
                              splinesteps=20, fill=fill, outline=border, width=1)

    class Action(tk.Canvas):
        def __init__(self, master, text, command, primary):
            super().__init__(master, width=210, height=48, bg=bg, bd=0,
                             takefocus=True, highlightthickness=0)
            self.caption, self.command, self.primary = text, command, primary
            self.enabled = self.hover = False
            self.bind("<Configure>", self.draw)
            self.bind("<Enter>", lambda e: self.hovered(True))
            self.bind("<Leave>", lambda e: self.hovered(False))
            self.bind("<FocusIn>", self.draw)
            self.bind("<FocusOut>", self.draw)
            self.bind("<Button-1>", self.run)
            self.bind("<Return>", self.run)
            self.bind("<space>", self.run)

        def run(self, event):
            if self.enabled:
                self.command()

        def hovered(self, value):
            self.hover = value
            self.draw()

        def enable(self, value):
            self.enabled = bool(value)
            self.config(cursor="hand2" if value else "arrow", takefocus=self.enabled)
            self.draw()

        def draw(self, event=None):
            w, h = self.winfo_width(), self.winfo_height()
            if w < 20:
                return
            self.delete("all")
            if self.primary:
                fill, border, fg = (deep if self.hover else teal), teal, white
            else:
                fill, border, fg = (tint if self.hover else white), "#87ada4", teal
            if not self.enabled:
                fill, border, fg = ("#e4e9e7" if self.primary else bg), line, "#748684"
            if self.focus_get() == self and self.enabled:
                rounded(self, 0, 0, w-1, h-1, 11, "#8bbdb5", "#8bbdb5")
            rounded(self, 2, 2, w-3, h-3, 9, fill, border)
            x, y = w//2 - (77 if not self.primary else 67), h//2
            self.create_line(x,y-8, x,y+2, fill=fg, width=2)
            self.create_line(x-5,y-2, x,y+3, x+5,y-2, fill=fg, width=2)
            self.create_line(x-7,y+3, x-7,y+7, x+7,y+7, x+7,y+3, fill=fg, width=1.6)
            self.create_text(w//2+12, y, text=self.caption, fill=fg, font=font(15, True))

    class Window:
        def __init__(self):
            self.parent = Path(parent).expanduser().resolve()
            self.record = self.timer = self.photo = None
            self.busy = self.closing = False
            self.version = 0
            self.events = queue.Queue()
            self.lookup_stop = threading.Event()
            self.stop = threading.Event()
            self.entry_value = tk.StringVar()
            self.keep = tk.BooleanVar(value=False)

            body = tk.Frame(root, bg=bg)
            body.pack(fill="both", expand=True, padx=26, pady=(20, 19))
            header = tk.Frame(body, bg=bg)
            header.pack(fill="x")
            mark = tk.Canvas(header, width=39, height=39, bg=bg, bd=0, highlightthickness=0)
            mark.pack(side="left", padx=(0, 12))
            rounded(mark, 1, 1, 38, 38, 10, teal, teal)
            for x1,x2 in ((8,19),(31,20)):
                mark.create_polygon(x1,11, x2,14, x2,29, x1,26, fill=white)
            mark.create_line(19,10,19,29,fill=teal,width=2)
            label(header, APP, 23, ink, True).pack(side="left")
            link(header, "digitalna.nsk.hr  ↗", lambda: webbrowser.open(
                self.record.url if self.record else SITE), 14).pack(side="right")

            search = tk.Frame(body, bg=bg)
            search.pack(fill="x", pady=(20, 15))
            label(search, "Source ID", 14, ink, True).pack(side="left", padx=(0, 14))
            self.example = link(search, "Try 852560", lambda: self.fill("852560"))
            self.example.pack(side="right", padx=(14, 0))
            self.field = tk.Frame(search, bg=white, highlightthickness=1,
                                  highlightbackground=line, highlightcolor=teal)
            self.field.pack(fill="x", expand=True, side="left")
            self.clear = link(self.field, "×", lambda: self.fill(""), 21)
            self.clear.pack(side="right", padx=(6, 12))
            self.entry = tk.Entry(self.field, textvariable=self.entry_value, font=font(17),
                                  bg=white, fg=ink, insertbackground=teal, relief="flat",
                                  highlightthickness=0, disabledbackground=white, disabledforeground=muted)
            self.entry.pack(side="left", fill="x", expand=True, padx=(12, 0), pady=9)
            self.entry.bind("<FocusIn>", lambda e: self.field.config(highlightbackground=teal))
            self.entry.bind("<FocusOut>", lambda e: self.field.config(highlightbackground=line))
            self.entry.bind("<Return>", lambda e: self.changed(immediate=True))
            self.entry_value.trace_add("write", self.changed)

            card = tk.Frame(body, bg=white, highlightthickness=1, highlightbackground=line)
            card.pack(fill="both", expand=True)
            side = tk.Frame(card, bg=pale, width=218)
            side.pack(side="left", fill="y")
            side.pack_propagate(False)
            self.caption = label(side, "Scan preview", 13, muted, True)
            self.caption.pack(side="bottom", pady=(8, 18))
            self.preview = tk.Canvas(side, bg=pale, bd=0, highlightthickness=0)
            self.preview.pack(fill="both", expand=True)
            self.preview.bind("<Configure>", self.draw_cover)
            detail = tk.Frame(card, bg=white)
            detail.pack(side="left", expand=True, fill="both", padx=(20, 12), pady=(17, 15))
            toolbar = tk.Frame(detail, bg=white)
            toolbar.pack(fill="x", pady=(0, 12))
            label(toolbar, "CATALOGUE RECORD", 11, muted, True).pack(side="left")
            self.copy = link(toolbar, "Copy details", self.copy_details)
            self.copy.pack(side="right", padx=(0, 6))
            self.copy.config(fg=muted)
            self.text = tk.Text(detail, bg=white, fg=ink, relief="flat", wrap="word",
                                height=6, width=25, highlightthickness=0, bd=0, padx=0,
                                font=font(14), cursor="arrow", takefocus=True, spacing2=1,
                                selectbackground="#b7e5d7", selectforeground=ink)
            scrollbar = ttk.Scrollbar(detail, command=self.text.yview)
            scrollbar.pack(side="right", fill="y")
            self.text.config(yscrollcommand=scrollbar.set)
            self.text.pack(fill="both", expand=True, side="left", padx=(0, 6))
            self.text.tag_configure("title", font=(serif,-21), foreground=ink, spacing3=14, spacing2=3)
            self.text.tag_configure("field", font=font(13, True), foreground=muted, spacing3=3)
            self.text.tag_configure("value", font=font(15), foreground=ink, spacing3=11, spacing2=2)
            self.text.tag_configure("hint", font=font(15), foreground=muted, spacing2=5)
            self.show_empty()

            controls = tk.Frame(body, bg=bg)
            controls.pack(fill="x", pady=(15, 0))
            label(controls, "Save to", 14, ink, True).pack(side="left", padx=(0, 14))
            self.change = link(controls, "Change…", self.choose)
            self.change.pack(side="right")
            self.show = link(controls, "Open folder", self.open_folder)
            self.show.pack(side="right", padx=(9, 18))
            self.destination = label(controls, "", 14, muted, anchor="w")
            self.destination.pack(fill="x", expand=True, side="left")
            self.destination.bind("<Configure>", self.location)
            self.checkbox = tk.Checkbutton(body, text="Keep images with PDF", variable=self.keep,
                                  bg=bg, activebackground=bg, fg=ink, activeforeground=ink,
                                  selectcolor=white, font=font(14), highlightthickness=0, bd=0)
            self.checkbox.pack(anchor="w", pady=(10, 7))
            actions = tk.Frame(body, bg=bg)
            actions.pack(fill="x")
            self.images = Action(actions, "Download images", lambda: self.start(False), False)
            self.images.pack(side="left", fill="x", expand=True, padx=(0, 5))
            self.pdf = Action(actions, "Download PDF", lambda: self.start(True), True)
            self.pdf.pack(side="left", fill="x", expand=True, padx=(5, 0))
            self.bar = tk.Canvas(body, height=4, bg=line, bd=0, highlightthickness=0)
            self.bar.pack(fill="x", padx=2, pady=(12, 8))
            self.percent = 0
            self.bar.bind("<Configure>", lambda e: self.progress(self.percent))
            footer = tk.Frame(body, bg=bg)
            footer.pack(fill="x")
            self.cancel = link(footer, "Cancel", self.cancel_job)
            self.status = label(footer, "", 13, muted, anchor="w", justify="left", wraplength=605)
            self.status.pack(fill="x", side="left", expand=True)
            self.changed()
            self.entry.focus_set()
            root.protocol("WM_DELETE_WINDOW", self.close)
            if sys.platform == "darwin":
                root.createcommand("tk::mac::Quit", self.close)
            root.after(75, self.poll)
            if initial:
                self.fill(initial)

        def progress(self, fraction):
            self.percent = fraction
            self.bar.delete("all")
            self.bar.create_rectangle(0,0,int(self.bar.winfo_width()*fraction),5,
                                      width=0, fill=teal)

        def draw_cover(self, event=None):
            c = self.preview
            w, h = c.winfo_width(), c.winfo_height()
            c.delete("all")
            if min(w,h) < 40:
                return
            if self.photo:
                im = self.photo.copy()
                im.thumbnail((w-32,h-26), Image.Resampling.LANCZOS)
                self.cover = ImageTk.PhotoImage(im)
                x, y = (w-im.width)//2, (h-im.height)//2+3
                c.create_rectangle(x-1,y, x+im.width+2,y+3+im.height, width=0, fill="#c6d3cd")
                c.create_image(w//2,h//2+3,image=self.cover)
            else:
                x, y = w//2, h//2+4
                for shift,fill in [(7,"#d1dfd9"),(3,"#f6faf8"),(0,white)]:
                    c.create_rectangle(x-48+shift,y-66+shift,x+46+shift,y+64+shift,
                                       fill=fill,outline="#b7cbc2")
                c.create_line(x-37,y-65,x-37,y+64,fill="#c9dbd2")
                for dy, length in [(-40,51),(-32,40),(-12,46),(-4,48),(4,33)]:
                    c.create_line(x-24,y+dy,x-24+length,y+dy,fill="#bdd1c7",width=2)
                c.create_polygon(x+18,y-66,x+30,y-66,x+30,y-37,x+24,y-42,x+18,y-37,
                                 fill=teal,outline="")

        def show_empty(self, loading=False):
            self.text.config(state="normal")
            self.text.delete("1.0", "end")
            self.text.insert("end", "Looking up the record…\n" if loading else "Find a digitized item\n", "title")
            self.text.insert("end", "Requesting the catalogue details from NSK." if loading else
                             "Enter a source ID or paste a link from digitalna.nsk.hr. The title, author, "
                             "publication details and other catalogue fields will appear here.", "hint")
            self.text.config(state="disabled")

        def show_record(self, item):
            self.record = item
            n = len(item.pages)
            self.caption.config(text=f"{n} scan" + ("" if n==1 else "s") if n else "No scans")
            self.text.config(state="normal")
            self.text.delete("1.0", "end")
            self.text.insert("end", item.title+"\n", "title")
            for key, value in item.metadata:
                self.text.insert("end", key+"\n", "field")
                self.text.insert("end", value+"\n", "value")
            self.text.config(state="disabled")
            self.text.yview_moveto(0)
            self.copy.config(fg=teal)
            self.toggle()
            self.status.config(text=item.problem or "Ready   ·   Full-resolution JPEGs and lossless PDF conversion",
                               fg=red if item.problem else teal)
            self.location()

        def copy_details(self):
            if not self.record:
                return
            root.clipboard_clear()
            root.clipboard_append(self.record.details())
            self.copy.config(text="Copied")
            root.after(1600, lambda: self.copy.config(text="Copy details"))

        def location(self, event=None):
            path = self.parent
            try:
                path = path / source_id(self.entry_value.get())
            except ValueError:
                pass
            try:
                dest = "~/" + str(path.relative_to(Path.home()))
            except ValueError:
                dest = str(path)
            width = max(25, int(self.destination.winfo_width()/7.8))
            self.destination.config(text=dest if len(dest)<=width else "…"+dest[-width+1:])

        def choose(self):
            if self.busy:
                return
            path = filedialog.askdirectory(parent=root, title="Choose a parent folder", initialdir=str(self.parent))
            if path:
                self.parent = Path(path)
                self.location()

        def open_folder(self):
            folder = self.parent / self.record.number if self.record else self.parent
            reveal(folder if folder.is_dir() else self.parent if self.parent.is_dir() else Path.home())

        def fill(self, value):
            if not self.busy:
                self.entry_value.set(value)
                self.entry.focus_set()
                self.entry.icursor("end")

        def toggle(self):
            enabled = self.record and self.record.pages and not self.busy
            self.images.enable(enabled)
            self.pdf.enable(enabled)
            self.entry.config(state="disabled" if self.busy else "normal")
            self.checkbox.config(state="disabled" if self.busy else "normal")
            for widget in (self.change, self.example, self.clear):
                widget.config(fg=muted if self.busy else teal)
            if self.busy:
                self.cancel.pack(side="right")
            else:
                self.cancel.pack_forget()

        def changed(self, *args, immediate=False):
            if self.busy:
                return
            if self.timer is not None:
                root.after_cancel(self.timer)
                self.timer = None
            self.lookup_stop.set()
            self.lookup_stop = threading.Event()
            self.version += 1
            self.record = self.photo = None
            self.draw_cover()
            self.caption.config(text="Scan preview")
            self.copy.config(fg=muted)
            self.show_empty()
            self.toggle()
            self.location()
            self.progress(0)
            value = self.entry_value.get().strip()
            self.status.config(text="Select a record to start.", fg=muted)
            if not value:
                return
            try:
                number = source_id(value)
            except ValueError as exc:
                self.status.config(text=str(exc), fg=red)
                return
            self.status.config(text="Looking up source "+number+"…", fg=muted)
            self.timer = root.after(0 if immediate else 600, lambda: self.lookup(number))

        def lookup(self, number):
            self.timer = None
            self.show_empty(True)
            version, stop = self.version, self.lookup_stop
            def worker():
                send = lambda key, value: self.events.put((version, key, value))
                client = NSK(number, stop, lambda s: send("note", s))
                try:
                    record = client.record()
                    send("record", record)
                    if record.pages:
                        try:
                            image = client.preview(record.pages[0])
                            if image is not None:
                                send("preview", image)
                        except Exception:
                            pass  # An optional thumbnail never blocks the download.
                except Cancelled:
                    pass
                except Exception as exc:
                    send("lookup_error", str(exc))
                finally:
                    client.close()
            threading.Thread(target=worker, daemon=True).start()

        def start(self, pdf):
            if self.busy or not self.record or not self.record.pages:
                return
            record, parent, keep = self.record, self.parent, self.keep.get()
            version = self.version
            self.busy = True
            self.stop = stop = threading.Event()
            self.toggle()
            self.progress(0)
            self.status.config(text="Preparing the download…", fg=muted)
            def worker():
                send = lambda key, value: self.events.put((version,key,value))
                client = NSK(record.number, stop, lambda msg: send("status",msg))
                try:
                    path = download(client, record, parent, pdf, keep,
                                    lambda *args: send("progress",args))
                    send("done", path)
                except Cancelled:
                    send("cancelled", None)
                except Exception as exc:
                    send("error", str(exc))
                finally:
                    client.close()
            threading.Thread(target=worker, daemon=True).start()

        def cancel_job(self):
            if self.busy:
                self.stop.set()
                self.status.config(text="Cancelling after the current network read…", fg=muted)

        def close(self):
            self.lookup_stop.set()
            if self.busy:
                self.closing = True
                self.cancel_job()
            else:
                root.destroy()

        def poll(self):
            while not self.events.empty():
                version, kind, value = self.events.get()
                if version != self.version:
                    continue
                if kind == "record":
                    self.show_record(value)
                elif kind == "preview":
                    self.photo = value
                    self.draw_cover()
                elif kind == "lookup_error":
                    self.show_empty()
                    self.status.config(text=value[:200], fg=red)
                elif kind == "note" and not self.record:
                    self.status.config(text=value[:160], fg=muted)
                elif kind == "status" and not self.stop.is_set():
                    self.status.config(text=value[:160], fg=muted)
                elif kind == "progress" and not self.stop.is_set():
                    done,total,msg = value
                    self.progress(done/total)
                    self.status.config(text=msg, fg=muted)
                elif kind in ("done","cancelled","error"):
                    self.busy = False
                    if self.closing:
                        root.destroy()
                        return
                    self.toggle()
                    if kind == "done":
                        self.progress(1)
                        msg = (f"Saved and verified {value.name}" if value.is_file() else
                               f"Saved and verified {len(self.record.pages)} images")
                        self.status.config(text=msg+"   ·   Click Open folder to view.", fg=teal)
                    elif kind == "cancelled":
                        self.status.config(text="Cancelled. Completed JPEGs are safe to reuse.", fg=muted)
                    else:
                        self.status.config(text="Download stopped. Completed files were kept.", fg=red)
                        messagebox.showerror("NSK Downloader", value, parent=root)
            root.after(80,self.poll)

    window = Window()
    root.mainloop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?", help="Numeric ID or an NSK item/viewer URL")
    parser.add_argument("--output", "-o", type=Path, default=DEFAULT_DIR, help="Parent folder")
    parser.add_argument("--mode", choices=["info","images","pdf","both"],
                        help="Run without opening the desktop window")
    args = parser.parse_args()
    if not args.mode:
        gui(args.source or "", args.output)
        return
    if not args.source:
        parser.error("A source ID is required in command-line mode.")
    try:
        client = NSK(args.source, threading.Event(), print)
        try:
            record = client.record()
            print(record.title)
            for key, value in record.metadata:
                print(f"{key}: {value}")
            print(f"{len(record.pages)} scans")
            if args.mode == "info":
                if record.problem:
                    print(record.problem)
                return
            result = download(client, record, args.output, args.mode in ("pdf","both"),
                              args.mode == "both", lambda i,n,s: print(s, flush=True))
            print(result)
        finally:
            client.close()
    except (DownloadError, OSError, ValueError, pikepdf.PdfError) as exc:
        parser.exit(1, f"NSK Downloader: {exc}\n")


if __name__ == "__main__":
    main()
