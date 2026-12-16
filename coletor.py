"""Coleta o Semanário da Câmara de Avaré e gera public/index.html.
Se algo vier estranho, termina com erro e nada é publicado."""
import io, json, re, sys, time, unicodedata
from pathlib import Path
from urllib.parse import urljoin
from urllib.robotparser import RobotFileParser

BASE = "https://www.camaraavare.sp.gov.br/"
ANOS = (2025, 2026)  # a legislatura atual começou em 1º/01/2025
AGENTE = "avare-de-olho (github.com/fabiogoncalves04/avare-de-olho)"
VEREADORES = ["Adalgisa Lopes Ward", "Ana Paula Tiburcio de Godoy", "Everton Eduardo Machado",
    "Francisco Barreto de Monte Neto", "Hidalgo André de Freitas", "Jairo Alves de Azevedo",
    "Leonardo Pires Ripoli", "Luiz Cláudio da Costa", "Magno Greguer", "Maria Isabel Dadário",
    "Moacir Lima", "Pedro Fusco", "Samuel Paes"]

def liso(s):
    s = unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode()
    return " ".join(s.lower().split())
NOMES = {liso(n): n for n in VEREADORES}
TODOS = "Todos os vereadores"
AVISOS = []

CABECALHO = re.compile(r"^(SEMANÁRIO|camaraavare\.sp|Decreto Legislativo nº|Estância Turística de Avaré$|"
    r"Estado de São Paulo|Ano [IVX]+ - Edição|Câmara de Vereadores da Estância Turística de Avaré - |"
    r"Avenida Gilberto Filgueiras, nº 1631|Instituído pelo Decreto|DOCUMENTO ASSINADO|"
    r"Sino\.Siscam|\[Form field)")
INICIO = re.compile(r"^([-•–]\s+|INDICO\b|[Ss]eja[m]? oficiad)")
CARGO = re.compile(r"^(Vice-)?Presidente$|^[12]º?ª? ?Secretári[oa]$")
TIPOS = {"MOÇÕES": "M", "INDICAÇÕES": "I", "REQUERIMENTOS": "R"}

def grupo(tipo, texto):
    t = liso(texto)
    if tipo == "M" or re.search(r"aplauso|parabeniz|pesar|titulo de cidad|denomina|nomenclatura|"
                                r"comemorativ|semana municipal|dia municipal|calendario oficial|congratula", t):
        return "H"
    if tipo == "J": return "L"
    if re.search(r"inform[ae]|informacoes|esclarec|encaminhe resposta", t): return "P"
    if re.search(r"\b(rua|avenida|av\.|travessa|praca|bairro|rodovia|estrada|escola|ubs|emeb|cras|"
                 r"pronto.socorro|lago|parque|camping|portal|campo|balneario|corrego|vivenda)", t):
        return "B"
    return "O"

ASSUNTOS = [("iluminação", r"lampada|iluminacao"), ("conserto do calçamento", r"lajota|calcamento"),
    ("buracos", r"buraco"), ("lombadas ou redutores", r"lombada|redutor"),
    ("limpeza ou roçada", r"limpeza|rocad|entulho"), ("alambrado", r"alambrado"),
    ("sinalização", r"sinalizacao|faixas? de pedestre|placa")]
LUGAR = re.compile(r"\b(Rua|Avenida|Av\.|Travessa|Praça)\s+((?:(?:Dr\.|Prof\.)\s+)?[A-ZÀ-Ú][\wÀ-ú]+"
                   r"(?:\s+(?:(?:de|da|do|dos|das)\s+)?[A-ZÀ-Ú][\wÀ-ú]+)*)")

def chaves(texto):
    t = liso(texto)
    lugares = {("Av." if a in ("Avenida", "Av.") else a) + " " + b for a, b in LUGAR.findall(texto)}
    return sorted(f"{l}~{n}" for l in lugares for n, p in ASSUNTOS if re.search(p, t))

def data_sessao(texto):
    meses = "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro".split()
    m = re.search(r"sessao[^0-9]{0,40}?em (\d{1,2}) de (\w+) de (\d{4})", liso(texto))
    if not m or m[2] not in meses: return None
    return f"{m[3]}-{meses.index(m[2]) + 1:02d}-{int(m[1]):02d}"

def interpretar(paginas, url):
    """Recebe o texto de cada página. Devolve (itens, erros)."""
    linhas = [(l.strip(), p) for p, txt in enumerate(paginas, 1) for l in txt.splitlines()
              if l.strip() and not CABECALHO.match(l.strip())]
    tudo = " ".join(l for l, _ in linhas)
    ini = next((i for i, (l, _) in enumerate(linhas) if l.startswith("MOÇÕES, INDICAÇÕES")), None)
    if ini is None:
        return [], [f"{url}: tem indicações, mas o título da seção mudou"] if "INDICO ao" in tudo else []
    data = data_sessao(" ".join(l for l, _ in linhas[ini:ini + 8]))
    if not data: return [], [f"{url}: não achei a data da sessão"]
    itens, erros, tipo, autor, atual, secao = [], [], None, None, None, {}
    i = next((j for j in range(ini, len(linhas)) if linhas[j][0] in TIPOS), len(linhas))
    while i < len(linhas):
        l, p = linhas[i]
        if l.startswith(("_____", "AVISO DE", "CÂMARA DE VEREADORES DA ESTÂNCIA")): break
        secao.setdefault(tipo, []).append(l)
        dois = l + " " + (linhas[i + 1][0] if i + 1 < len(linhas) else "")
        if l in TIPOS:
            tipo, atual = TIPOS[l], None
        elif "TODOS OS VEREADORES" in l and l.isupper():
            autor, atual = TODOS, None
        elif l.isupper() and liso(l) in NOMES:
            autor, atual = NOMES[liso(l)], None
        elif l.isupper() and liso(dois) in NOMES:
            autor, atual = NOMES[liso(dois)], None
            secao.setdefault(tipo, []).append(linhas[i + 1][0]); i += 1
        elif CARGO.match(l):
            atual = None
        elif tipo and INICIO.match(l):
            atual = {"v": autor, "t": tipo, "p": p, "x": re.sub(r"^[-•–]\s+", "", l), "d": data, "u": url}
            itens.append(atual)
        elif l.isupper() and len(l) > 10 and not re.search(r"[\d.,]", l):
            if atual and "pesar" in liso(atual["x"]) and not linhas[i - 1][0].endswith((".", ":")):
                atual["x"] += " " + l  # nome em maiúsculas dentro do texto (ex.: nome de quem faleceu)
            else:
                erros.append(f"{url}: nome desconhecido ou formato novo: {l}")
        elif atual:
            atual["x"] += (" " if not atual["x"].endswith("-") else "") + l
        i += 1
    # contagem independente: expressões típicas x itens separados
    ocorrencias = r"(?i)\bsejam? (oficiad|consignad)"
    for t, padrao in (("I", r"\bINDICO\b"), ("R", ocorrencias), ("M", r"(?i)\bmoção de\b|" + ocorrencias[4:])):
        esperado = len(re.findall(padrao, " ".join(secao.get(t, []))))
        achado = sum(x["t"] == t for x in itens)
        dif = abs(esperado - achado)
        if dif:
            msg = f"{url}: tipo {t}: {esperado} no texto, {achado} separados"
            if dif <= 2 or (dif <= 5 and dif <= 0.25 * max(esperado, achado)):
                AVISOS.append(msg)  # diferença pequena: publica, mas avisa no site
            else:
                comecos = "; ".join(x["x"][:25] for x in itens if x["t"] == t)
                erros.append(msg + " | começos: " + comecos[:400])
    if any(x["v"] == TODOS and "pesar" not in liso(x["x"]) for x in itens):
        erros.append(f"{url}: item de 'todos os vereadores' que não é voto de pesar (autor possivelmente errado)")
    if not itens or any(x["v"] is None for x in itens):
        erros.append(f"{url}: seção vazia ou item sem autor")
    return itens, erros

def projetos(paginas, url):
    saida = []
    for p, txt in enumerate(paginas, 1):
        data = re.search(r"lidas na\s+Sessão\s+\w+\s+de\s+(\d\d)/(\d\d)/(\d{4})", " ".join(paginas))
        for m in re.finditer(r"(Projeto de [^\n•]*?n[ºo]\s*[\s\S]{0,12}?\d+/\d{4})\s*Autoria:\s*([^\n]+\n?[^\n]*)", txt):
            autor = next((n for k, n in NOMES.items() if liso(m[2]).startswith(k)), None)
            if autor and data:
                resto = re.split(r"\n\s*(?:•|Íntegra|DOCUMENTO)", txt[m.end():])[0]
                saida.append({"v": autor, "t": "J", "p": p, "u": url, "d": f"{data[3]}-{data[2]}-{data[1]}",
                              "x": " ".join((m[1] + ": " + resto).split())[:400]})
    return saida

def conferir(itens, edicoes, antigo):
    erros = []
    if len(edicoes) < 20: erros.append(f"só {len(edicoes)} edições na lista")
    if len(itens) < 100: erros.append(f"só {len(itens)} propostas: coleta incompleta")
    if sum("/2025/" in u for u in edicoes) < 30:
        erros.append("a lista do site não chegou a 2025: início da legislatura não coberto")
    if itens and min(x["d"] for x in itens) > "2025-03-15":
        erros.append(f"a sessão mais antiga é de {min(x['d'] for x in itens)}: faltam as primeiras sessões de 2025")
    if antigo:
        sumiu = set(antigo["edicoes"]) - set(edicoes)
        if sumiu: erros.append(f"{len(sumiu)} edições sumiram da lista")
        if len(itens) < len(antigo["itens"]): erros.append("menos propostas que na última versão boa")
        if len(itens) > len(antigo["itens"]) + 600: erros.append("salto estranho na quantidade")
    return erros

def main():
    import requests
    from pypdf import PdfReader
    web = requests.Session(); web.headers["User-Agent"] = AGENTE
    def baixar(u):
        for tentativa in range(3):
            try:
                r = web.get(u, timeout=60); r.raise_for_status(); time.sleep(1); return r
            except requests.RequestException:
                if tentativa == 2: raise
                time.sleep(10)
    robos = RobotFileParser()
    r = web.get(BASE + "robots.txt", timeout=60)
    if r.status_code not in (200, 404): sys.exit(f"robots.txt respondeu {r.status_code}")
    robos.parse(r.text.splitlines() if r.status_code == 200 else [])
    def permitido(u):
        if not robos.can_fetch(AGENTE, u): sys.exit(f"O site não permite robôs em {u}")
        return u

    edicoes = []
    for n in range(1, 70):
        html = baixar(permitido(f"{BASE}semanario2.php?&pagina={n}")).text
        links = [urljoin(BASE, h) for h in re.findall(r"""href=["']([^"']*semanarios2/\d{4}/\w+\.pdf)""", html)]
        do_ano = [u for u in links if any(f"/{a}/" in u for a in ANOS)]
        edicoes += [u for u in do_ano if u not in edicoes]
        if not do_ano: break

    arq = Path("dados.json")
    antigo = json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else None
    refazer = set(edicoes[:10])  # as mais novas são relidas, caso tenham correção
    guardadas = set(antigo["edicoes"]) - refazer if antigo else set()
    itens = [x for x in antigo["itens"] if x["u"] in guardadas] if antigo else []
    erros = []
    for u in edicoes:
        if u in guardadas: continue
        try:
            pags = [p.extract_text() or "" for p in PdfReader(io.BytesIO(baixar(permitido(u)).content)).pages]
            if len("".join(pags)) < 200: raise ValueError("PDF sem texto")
            novos, e = interpretar(pags, u)
            itens += novos + projetos(pags, u); erros += e
        except Exception as ex:
            erros.append(f"{u}: {ex}")
    vistos, unicos = set(), []
    for x in itens:
        k = (x["v"], x["d"], x["t"], liso(x["x"]))
        if k not in vistos:
            vistos.add(k); x["g"] = grupo(x["t"], x["x"]); x["k"] = chaves(x["x"]); unicos.append(x)
    erros += conferir(unicos, edicoes, antigo)
    if AVISOS: print(f"AVISO: contagem divergiu um pouco em {len(AVISOS)} verificações:\n" + "\n".join(AVISOS))
    if erros:
        print("NÃO PUBLICADO:\n" + "\n".join(erros)); sys.exit(1)

    dados = {"edicoes": edicoes, "itens": unicos}
    arq.write_text(json.dumps(dados, ensure_ascii=False, indent=0), encoding="utf-8")
    js = json.dumps({"vereadores": VEREADORES + [TODOS], "itens": unicos, "avisos": len(AVISOS)}, ensure_ascii=False).replace("<", "\\u003c")
    Path("public").mkdir(exist_ok=True)
    Path("public/index.html").write_text(
        Path("modelo.html").read_text(encoding="utf-8").replace("__DADOS__", js), encoding="utf-8")
    print(f"OK: {len(edicoes)} edições, {len(unicos)} propostas")

if __name__ == "__main__":
    main()
