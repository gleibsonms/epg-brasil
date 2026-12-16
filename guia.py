"""Gera um XMLTV sem URLs de origem, credenciais ou endereços de reprodução."""

import base64
import gzip
import http.client
import io
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from bisect import bisect_right
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode


BASE = Path(__file__).resolve().parent
LIMITE = 128 * 1024 * 1024
DATA = "%Y%m%d%H%M%S %z"
VENUS = "Venus TV SD.br"
URL = re.compile(r"(?i)(?:[a-z][a-z0-9+.-]*://|www\.|(?:username|password)\s*=|#EXTINF:)")


class Falha(Exception):
    """Somente mensagens fixas, apropriadas para o log público."""


def baixar(host, caminho, fonte):
    conexao = http.client.HTTPSConnection(host, timeout=70)
    try:
        conexao.request("GET", caminho, headers={"User-Agent": "WebG/1.0", "Accept-Encoding": "gzip"})
        resposta = conexao.getresponse()
        if resposta.status != 200:
            raise Falha(f"{fonte} retornou HTTP {resposta.status}.")
        return resposta.read(LIMITE + 1)
    finally:
        conexao.close()


def ler(dados, desejados):
    if dados.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(dados)) as gz:
            dados = gz.read(LIMITE + 1)
    if len(dados) > LIMITE or b"<!ENTITY" in dados or b"\0" in dados:
        raise Falha("Resposta fora dos limites de leitura.")
    raiz = ET.fromstring(dados)
    if raiz.tag != "tv":
        raise Falha("Esperado XMLTV.")
    declarados = {c.get("id") for c in raiz.findall("channel")} & set(desejados)
    grade = defaultdict(list)
    for programa in raiz.iterfind("programme"):
        canal = programa.get("channel")
        titulo = (programa.findtext("title") or "").strip()
        if canal not in declarados or not titulo or URL.search(titulo):
            continue
        if titulo.casefold().strip(". ") in {"programação não disponível", "to be announced"}:
            continue
        try:
            inicio, fim = (datetime.strptime(programa.attrib[k], DATA) for k in ("start", "stop"))
        except (KeyError, ValueError):
            continue
        if inicio < fim:
            grade[canal].append((inicio, fim, titulo))
    if not grade:
        raise Falha("Nenhum programa reconhecido na fonte.")
    return grade


def sem_conflitos(programas):
    """Seleção de intervalos sem sobreposição com máxima cobertura de tempo."""
    ordenados = sorted(programas, key=lambda p: (p[1], p[0]))
    finais = [p[1] for p in ordenados]
    melhor = [(0, 0)]
    escolhas = []
    for i, (inicio, fim, *_) in enumerate(ordenados):
        anterior = bisect_right(finais, inicio, 0, i)
        duracao, total = melhor[anterior]
        incluir = (duracao + int((fim - inicio).total_seconds()), total + 1)
        escolhas.append(anterior if incluir > melhor[-1] else None)
        melhor.append(max(melhor[-1], incluir))
    resultado = []
    i = len(ordenados)
    while i:
        i -= 1
        if escolhas[i] is not None:
            resultado.append(ordenados[i])
            i = escolhas[i]
    return resultado[::-1]


def xmltv(raiz, espaco="  "):
    # Evita que toda a programação ocupe uma única linha de vários megabytes.
    ET.indent(raiz, space=espaco)
    return (b'<?xml version="1.0" encoding="UTF-8"?>\n'
            + ET.tostring(raiz, encoding="utf-8") + b"\n")


def validar_privacidade(xml, segredos):
    texto = xml.decode("utf-8").casefold()
    if URL.search(texto) or any(s.casefold() in texto for s in segredos):
        raise Falha("Publicação interrompida pelo controle de privacidade.")
    return xml


def montar(nomes, principal, alternativas, externo, segredos, agora, reserva=None):
    raiz = ET.Element("tv", {"generator-info-name": "EPG Brasil"})
    grade = {}
    reserva = reserva or {}
    for chave, nome in nomes.items():
        programas = principal.get(chave, [])
        if not any(p[1] > agora for p in programas):
            programas = reserva.get(chave, [])
        secundaria = externo.get(alternativas.get(chave), [])
        if not any(p[1] > agora for p in programas):
            programas = secundaria
        if not chave or not any(p[1] > agora for p in programas):
            continue
        grade[chave] = sem_conflitos(programas)
        if secundaria and secundaria is not programas:
            # Mantém a fonte principal e acrescenta apenas horários posteriores.
            ultimo = grade[chave][-1][1]
            grade[chave].extend(sem_conflitos([p for p in secundaria if p[0] >= ultimo]))
        if grade[chave]:
            canal = ET.SubElement(raiz, "channel", id=chave)
            ET.SubElement(canal, "display-name", lang="pt").text = nome

    # Mesmo no modo de reserva, exige ampla cobertura dos canais mapeados.
    mapeados = nomes.keys() & alternativas.keys()
    if not grade or (len(grade) < len(nomes) * 0.8
                     and len(grade.keys() & mapeados) < max(1, len(mapeados) * 0.8)):
        raise Falha("Cobertura muito baixa. Última publicação preservada.")
    for chave in ("globo.sp.br", "globo.rio.br"):
        if chave in nomes and not any(p[0] <= agora < p[1] for p in grade.get(chave, [])):
            raise Falha("Sem programação vigente nos canais de referência.")

    for chave, programas in grade.items():
        for inicio, fim, titulo in programas:
            p = ET.SubElement(raiz, "programme", start=inicio.strftime(DATA),
                              stop=fim.strftime(DATA), channel=chave)
            ET.SubElement(p, "title", lang="pt").text = titulo
            # Alguns importadores exigem desc. Mantém somente o título público.
            ET.SubElement(p, "desc", lang="pt").text = titulo
    return validar_privacidade(xmltv(raiz), segredos)


# Outros IDs vistos no catálogo brasileiro do Open-EPG. Só reutilizamos os
# horários já aprovados do guia principal, sem consultar uma fonte adicional.
OUTROS_IDS = {
    "globo.sp.br": ("GloboSP.br", "GloboSaoPaulo.br"),
    "globo.rio.br": ("GloboRJ.br", "GloboRio.br"),
    "globo.minas.br": ("GloboBeloHorizonte.br",),
    "globo.brasilia.br": ("GloboBrasilia.br",),
    "globo.nordeste.br": ("GloboNordeste.br", "GloboRecife.br"),
    "globo.tv.bahia.br": ("GloboTVBahia.br",),
    "tv.sergipe.br": ("GloboAracaju.br",),
    "tv.clube.br": ("GloboTeresina.br",),
    "tv.tribuna.santos.br": ("GloboTVTribuna.br",),
    "globo.news.br": ("GloboNewsHD.br",),
    "record.br": ("RecordTVSaoPaulo.br",),
    "record-rj.br": ("RecordTVRJ.br",),
    "record.tv.bahia.br": ("RecordTVBahia.br",),
    "SBT.br": ("SBTSP.br", "SBTSaoPaulo.br"),
    "Cultura HD.br": ("Cultura.br",),
    "SPORTV.br": ("SporTVHD.br",),
    "sportv2.br": ("SporTV2HD.br",),
    "sportv3.br": ("SporTV3HD.br",),
    "hbo.family.br": ("HBOFamilyHD.br",),
    "hbo.signature.br": ("HBOSignatureHD.br",),
    "telecine.cult.br": ("TelecineCultHD.br",),
    "telecine.fun.br": ("TelecineFunHD.br",),
    "telecine.pipoca.br": ("TelecinePipocaHD.br",),
    "telecine.touch.br": ("TelecineTouchHD.br",),
    "Space HD.br": ("SpaceHD.br",),
    "Cartoon HD.br": ("CartoonNetworkBrazil.br",),
    "Gloob HD.br": ("GloobHD.br",),
    "discovery.kids.br": ("DiscoveryKidsHD.br",),
    "discovery.turbo.br": ("DiscoveryTurboHD.br",),
    "Discovery HomeAndHealth HD.br": ("DiscoveryHomeAndHealth.br",),
}


def equivalencias(nomes, alternativas):
    # Exclui origens regionais ou ambíguas e escolhe uma grade por destino
    # quando a lista tem mais de uma versão do mesmo canal.
    ignorar = {"Band Brasília.br", "sbt.br", "universal.br", "Telecine Action HD.br",
               "Telecine Touch HD.br", "tnt.series.br", "cinemax.br", "space.br"}
    # Um ID antigo pode ter saído do catálogo por pertencer a um grupo excluído.
    # Não o reintroduzir, nem com diferenças de maiúsculas e minúsculas.
    reservados = {chave.casefold() for chave in set(nomes) | set(alternativas)}
    candidatos = defaultdict(set)
    for original, destino in alternativas.items():
        if original not in nomes or original in ignorar:
            continue
        for novo in (destino, *OUTROS_IDS.get(original, ())):
            if novo and novo.casefold() not in reservados:
                candidatos[novo.casefold()].add((novo, original))
    return {novo: original for pares in candidatos.values() if len(pares) == 1
            for novo, original in pares}


def unificar(xml, nomes, alternativas, segredos, agora):
    """Gera uma opção de 48 horas sem alterar a grade original nem seus horários."""
    origem = ET.fromstring(xml)
    canais = {c.attrib["id"]: c for c in origem.iterfind("channel")}
    programas = defaultdict(list)
    limite = agora + timedelta(hours=48)
    for p in origem.iterfind("programme"):
        if (datetime.strptime(p.attrib["stop"], DATA) > agora
                and datetime.strptime(p.attrib["start"], DATA) < limite):
            programas[p.attrib["channel"]].append(p)

    destinos = {k: k for k in canais if k in programas}
    for novo, original in equivalencias(nomes, alternativas).items():
        if original in programas:
            destinos[novo] = original
    if not destinos:
        raise Falha("Sem horários para a versão de teste.")

    raiz = ET.Element("tv", origem.attrib)
    for novo, original in destinos.items():
        canal = canais[original]
        if novo != original:
            canal = deepcopy(canal)
            canal.set("id", novo)
        raiz.append(canal)
    for novo, original in destinos.items():
        for p in programas[original]:
            if novo != original:
                p = deepcopy(p)
                p.set("channel", novo)
            raiz.append(p)
    return validar_privacidade(xmltv(raiz, espaco=""), segredos)


def gerar():
    servidor, login, senha, catalogo = (os.environ.pop(k).strip() for k in (
        "WEBG_SERVIDOR", "WEBG_LOGIN", "WEBG_SENHA", "WEBG_CANAIS"))
    if not (login and senha and catalogo and re.fullmatch(r"[a-zA-Z0-9.-]+", servidor)):
        raise Falha("Revise a configuração privada do ambiente.")
    nomes = json.loads(gzip.decompress(base64.b64decode(catalogo, validate=True)))
    alternativas = json.loads((BASE / "alternativas.json").read_text(encoding="utf-8"))
    consulta = urlencode({"username": login, "password": senha})
    reserva = ler((BASE / "reserva.xml.gz").read_bytes(), nomes)
    try:
        principal = ler(baixar(servidor, "/xmltv.php?" + consulta, "Origem"), nomes)
    except (Falha, OSError, http.client.HTTPException, EOFError, ET.ParseError):
        print("::warning::Origem indisponível. Usando registros ainda válidos e o guia alternativo.")
        principal = {}
    try:
        externo = ler(baixar("vinnyoliveira.github.io", "/epg-br/epg.xml.gz", "Complemento"),
                      alternativas.values())
    except (Falha, OSError, http.client.HTTPException, EOFError, ET.ParseError):
        print("::warning::Complemento indisponível.")
        externo = {}
    if not principal and not externo:
        raise Falha("As duas fontes estão indisponíveis. Última publicação preservada.")
    agora = datetime.now(timezone.utc)
    # UHD e HD+ compartilham o mesmo ID. A fonte principal declara o canal,
    # mas pode vir sem horários. Desta fonte pública só aceitamos esse canal.
    if VENUS in nomes and not any(p[1] > agora for p in principal.get(VENUS, ())):
        try:
            dados = baixar("raw.githubusercontent.com", "/rootcoder/epgtv/main/guide.xml.gz", "Venus")
            programas = ler(dados, {"VENUS"})["VENUS"]
            if any(p[0] <= agora < p[1] for p in programas):
                reserva[VENUS] = programas
        except (Falha, OSError, http.client.HTTPException, EOFError, ET.ParseError):
            print("::warning::Complemento de Venus indisponível.")
    segredos = (servidor, login, senha)
    xml = montar(nomes, principal, alternativas, externo, segredos, agora, reserva)
    # Todas as opções são derivadas do mesmo conteúdo já validado.
    amostra = ET.Element("tv", {"generator-info-name": "EPG Brasil"})
    for item in ET.fromstring(xml):
        if item.get("id" if item.tag == "channel" else "channel") in {"globo.sp.br", "globo.rio.br"}:
            amostra.append(item)
    arquivos = {"guia.xml": xml, "guia.xml.gz": gzip.compress(xml, mtime=0),
                "globo.xml": xmltv(amostra)}
    try:
        teste = unificar(xml, nomes, alternativas, segredos, agora)
        arquivos.update({"unificado.xml": teste, "unificado.xml.gz": gzip.compress(teste, mtime=0)})
        print("Teste validado.", teste.count(b"<channel "), "IDs e", len(teste), "bytes.")
    except Exception:
        # A versão opcional nunca deve interromper a atualização do guia principal.
        print("::warning::Versão de teste indisponível.")
    destino = BASE / "public"
    destino.mkdir(exist_ok=True)
    if destino.is_symlink() or any(p.name not in arquivos or p.is_symlink() for p in destino.iterdir()):
        raise Falha("A pasta pública não está isolada.")
    for nome, conteudo in arquivos.items():
        (destino / nome).write_bytes(conteudo)
    print("XMLTV validado.", xml.count(b"<channel "), "IDs e", xml.count(b"<programme "), "programas.")


if __name__ == "__main__":
    try:
        gerar()
    except Falha as erro:
        sys.exit(str(erro))
    except Exception as erro:
        # Erros de rede e parsing podem incluir parte da URL ou dos dados privados.
        sys.exit(f"Publicação interrompida ({type(erro).__name__}).")
