#!/usr/bin/env python3
"""Teste do web service de Consulta Cadastro da NF-e (CadConsultaCadastro4), UF por UF.

Rodada 1: cada UF é consultada no endereço que o mapa do plano indica para ela.
Rodada 2: as UFs que não usam a SVRS são consultadas também no endereço da SVRS,
para ver se ela responde por outras UFs (por exemplo, a partir do CCC).

Mesmo sem habilitação, a recusa diz muito: 410 = a SVRS não atende aquela UF;
257 = atende a UF, mas o CNPJ do certificado não é emissor de NF-e.

O certificado A1 (.pfx) é lido só na máquina onde o script roda. A chave é
gravada numa pasta temporária com permissão restrita e apagada ao final.

Uso rápido:
    python teste_cadastro.py --simular
    python teste_cadastro.py --certificado /caminho/certificado.pfx
"""

import argparse
import csv
import datetime
import getpass
import os
import pathlib
import shutil
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

SVRS = "https://cad.svrs.rs.gov.br/ws/cadconsultacadastro/cadconsultacadastro4.asmx"

# Endereços de produção (docs/plano-api-cnpj.md, item 2), conferidos no teste de
# 10/12/2026. A SVRS respondeu 257 (UF atendida) para as 17 UFs abaixo e 410
# (UF não atendida) para AM, BA, MA, MG, MS, MT, PE e SP. GO e PR também
# passaram pela SVRS, mas têm servidor próprio, que respondeu.
# MA não tem endereço conhecido (410 na SVRS).
ENDERECOS = {
    **{uf: SVRS for uf in (
        "AC", "AL", "AP", "CE", "DF", "ES", "PA", "PB", "PI",
        "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "TO",
    )},
    "AM": "https://nfe.sefaz.am.gov.br/services2/services/CadConsultaCadastro4",
    "BA": "https://nfe.sefaz.ba.gov.br/webservices/CadConsultaCadastro4/CadConsultaCadastro4.asmx",
    "GO": "https://nfe.sefaz.go.gov.br/nfe/services/CadConsultaCadastro4",
    "MG": "https://nfe.fazenda.mg.gov.br/nfe2/services/CadConsultaCadastro4",
    "MS": "https://nfe.sefaz.ms.gov.br/ws/CadConsultaCadastro4",
    "MT": "https://nfe.sefaz.mt.gov.br/nfews/v2/services/CadConsultaCadastro4",
    "PE": "https://nfe.sefaz.pe.gov.br/nfe-service/services/CadConsultaCadastro4",
    "PR": "https://nfe.sefa.pr.gov.br/nfe/CadConsultaCadastro4",
    "SP": "https://nfe.fazenda.sp.gov.br/ws/cadconsultacadastro4.asmx",
}

# UFs cujo servidor só aceita nfeDadosMsg dentro de <consultaCadastro> (teste de 10/12/2026).
EMBRULHAR = {"MT"}

UFS = [
    "AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA",
    "PB", "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO",
]

NS_WSDL = "http://www.portalfiscal.inf.br/nfe/wsdl/CadConsultaCadastro4"
ACAO = NS_WSDL + "/consultaCadastro"

COLUNAS = [
    "data_hora", "rodada", "uf", "cnpj", "endereco", "soap", "http", "tempo_ms",
    "cStat", "xMotivo", "ocorrencias", "inscricoes", "situacao", "interpretacao", "erro",
]


# ----------------------------------------------------------------- mensagens

def mensagem(uf, cnpj):
    return (
        '<ConsCad xmlns="http://www.portalfiscal.inf.br/nfe" versao="2.00">'
        f"<infCons><xServ>CONS-CAD</xServ><UF>{uf}</UF><CNPJ>{cnpj}</CNPJ></infCons>"
        "</ConsCad>"
    )


def envelope(msg, soap, embrulhar=False):
    """Monta o envelope SOAP. embrulhar=True põe nfeDadosMsg dentro de
    <consultaCadastro>, como alguns servidores Java (ex.: MT) parecem exigir."""
    dados = f'<nfeDadosMsg xmlns="{NS_WSDL}">{msg}</nfeDadosMsg>'
    if embrulhar:
        dados = f'<consultaCadastro xmlns="{NS_WSDL}">{dados}</consultaCadastro>'
    if soap == "1.2":
        corpo = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<soap12:Envelope xmlns:soap12="http://www.w3.org/2003/05/soap-envelope">'
            f"<soap12:Body>{dados}</soap12:Body>"
            "</soap12:Envelope>"
        )
        cabecalhos = {"Content-Type": f'application/soap+xml; charset=utf-8; action="{ACAO}"'}
    else:
        corpo = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
            f"<soap:Body>{dados}</soap:Body>"
            "</soap:Envelope>"
        )
        cabecalhos = {"Content-Type": "text/xml; charset=utf-8", "SOAPAction": f'"{ACAO}"'}
    return corpo, cabecalhos


def _nome(tag):
    return tag.rsplit("}", 1)[-1]


def analisar(texto):
    """Extrai cStat, xMotivo e as inscrições de uma resposta retConsCad."""
    res = {"cStat": "", "xMotivo": "", "inscricoes": [], "falha_soap": ""}
    try:
        raiz = ET.fromstring(texto.encode("utf-8") if isinstance(texto, str) else texto)
    except ET.ParseError:
        return res
    for el in raiz.iter():
        nome = _nome(el.tag)
        if nome == "infCons" and not res["cStat"]:
            for filho in el:
                if _nome(filho.tag) in ("cStat", "xMotivo"):
                    res[_nome(filho.tag)] = (filho.text or "").strip()
        elif nome == "infCad":
            res["inscricoes"].append(
                {_nome(f.tag): (f.text or "").strip() for f in el if len(f) == 0}
            )
        elif nome in ("faultstring", "Text") and not res["falha_soap"]:
            res["falha_soap"] = (el.text or "").strip()
    return res


def interpretar(res, http, erro):
    if erro:
        return "falha de conexão"
    c = res["cStat"]
    if c in ("111", "112"):
        return "responde"
    if c == "656":
        return "consumo indevido (parar)"
    if c == "257":
        return "solicitante não habilitado"
    if c == "410":
        return "UF não atendida neste endereço"
    if c == "215":
        return "falha de schema"
    if c:
        motivo = res["xMotivo"].lower()
        if "nao cadastrado" in motivo or "não cadastrado" in motivo or c == "259":
            return "não encontrou o CNPJ"
        return "recusou"
    if res["falha_soap"]:
        return "erro SOAP"
    return f"sem resposta válida (HTTP {http})"


# -------------------------------------------------------------- certificado

def preparar_certificado(caminho_pfx, pasta):
    from cryptography.hazmat.primitives.serialization import (
        Encoding, NoEncryption, PrivateFormat, pkcs12,
    )

    senha = os.environ.get("SENHA_CERTIFICADO")
    if senha is None:
        senha = getpass.getpass("Senha do certificado A1: ")
    dados = pathlib.Path(caminho_pfx).read_bytes()
    try:
        chave, cert, extras = pkcs12.load_key_and_certificates(dados, senha.encode() or None)
    except ValueError:
        sys.exit("Não foi possível abrir o certificado: senha errada ou arquivo inválido.")

    try:
        validade = cert.not_valid_after_utc
        agora = datetime.datetime.now(datetime.timezone.utc)
    except AttributeError:  # cryptography antiga
        validade = cert.not_valid_after
        agora = datetime.datetime.utcnow()
    print(f"Certificado: {cert.subject.rfc4514_string()}")
    print(f"Válido até:  {validade:%d/%m/%Y}")
    if validade < agora:
        sys.exit("O certificado está vencido.")

    pem_cert = cert.public_bytes(Encoding.PEM) + b"".join(
        c.public_bytes(Encoding.PEM) for c in (extras or [])
    )
    pem_chave = chave.private_bytes(Encoding.PEM, PrivateFormat.TraditionalOpenSSL, NoEncryption())
    arq_cert = os.path.join(pasta, "cert.pem")
    arq_chave = os.path.join(pasta, "chave.pem")
    for arq, conteudo in ((arq_cert, pem_cert), (arq_chave, pem_chave)):
        fd = os.open(arq, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(conteudo)
    return arq_cert, arq_chave


def montar_cadeia(caminho, pasta):
    """Junta a cadeia padrão (certifi) com os certificados da ICP-Brasil."""
    import certifi
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding

    origem = pathlib.Path(caminho)
    arquivos = [origem] if origem.is_file() else sorted(p for p in origem.rglob("*") if p.is_file())
    partes = [pathlib.Path(certifi.where()).read_bytes()]
    total = 0
    for arq in arquivos:
        dados = arq.read_bytes()
        try:
            certs = x509.load_pem_x509_certificates(dados)
        except ValueError:
            try:
                certs = [x509.load_der_x509_certificate(dados)]
            except ValueError:
                continue
        for c in certs:
            partes.append(c.public_bytes(Encoding.PEM))
            total += 1
    destino = os.path.join(pasta, "cadeia.pem")
    pathlib.Path(destino).write_bytes(b"\n".join(partes))
    print(f"Cadeia ICP-Brasil: {total} certificados adicionados.")
    return destino


# ---------------------------------------------------------------- consulta

def enviar(sessao, url, uf, cnpj, soap, timeout, embrulhar=False):
    import requests

    corpo, cabecalhos = envelope(mensagem(uf, cnpj), soap, embrulhar)
    inicio = time.monotonic()
    try:
        r = sessao.post(url, data=corpo.encode("utf-8"), headers=cabecalhos, timeout=timeout)
    except requests.exceptions.SSLError as e:
        return {"http": "", "ms": "", "texto": "", "erro": f"TLS: {str(e)[:300]}"}
    except requests.RequestException as e:
        return {"http": "", "ms": "", "texto": "", "erro": f"{type(e).__name__}: {str(e)[:300]}"}
    ms = int((time.monotonic() - inicio) * 1000)
    return {"http": r.status_code, "ms": ms, "texto": r.text, "erro": ""}


def consultar(sessao, url, uf, cnpj, args):
    """Envia em SOAP 1.2; no modo auto, tenta SOAP 1.1 se a 1.2 não trouxer cStat.
    UFs em EMBRULHAR já vão com <consultaCadastro>; se vier falha de schema (215),
    repete com a outra forma de envelope."""
    versoes = ["1.2", "1.1"] if args.soap == "auto" else [args.soap]
    primeira = True

    def tentar(embrulhar):
        nonlocal primeira
        for soap in versoes:
            if not primeira:
                time.sleep(args.intervalo)
            primeira = False
            resp = enviar(sessao, url, uf, cnpj, soap, args.timeout, embrulhar)
            res = analisar(resp["texto"]) if resp["texto"] else analisar("")
            rotulo = soap + ("+consultaCadastro" if embrulhar else "")
            if res["cStat"] or resp["erro"]:
                break
        return rotulo, resp, res

    embrulhar = uf in EMBRULHAR and url != SVRS
    rotulo, resp, res = tentar(embrulhar)
    if res["cStat"] == "215":
        r2 = tentar(not embrulhar)
        if r2[2]["cStat"] and r2[2]["cStat"] != "215":
            return r2
    return rotulo, resp, res


def ler_cnpjs(caminho):
    cnpjs = {}
    with open(caminho, newline="", encoding="utf-8-sig") as f:
        for linha in csv.DictReader(f, delimiter=";"):
            uf = (linha.get("uf") or "").strip().upper()
            cnpj = "".join(ch for ch in (linha.get("cnpj") or "") if ch.isalnum()).upper()
            if uf in UFS and len(cnpj) == 14:
                cnpjs[uf] = cnpj
    return cnpjs


def main():
    p = argparse.ArgumentParser(description="Teste do web service de Consulta Cadastro por UF.")
    p.add_argument("--certificado", help="arquivo .pfx do certificado A1 (e-CNPJ)")
    p.add_argument("--cnpjs", default="cnpjs_teste.csv", help="CSV uf;cnpj;observacao (padrão: cnpjs_teste.csv)")
    p.add_argument("--ca-icp", help="arquivo ou pasta com os certificados das ACs da ICP-Brasil")
    p.add_argument("--rodada", choices=["1", "2", "ambas"], default="ambas")
    p.add_argument("--ufs", help="limitar a estas UFs, ex.: RO,PA,SP")
    p.add_argument("--intervalo", type=float, default=5.0, help="segundos entre consultas (padrão 5)")
    p.add_argument("--timeout", type=float, default=30.0, help="segundos de espera por consulta (padrão 30)")
    p.add_argument("--soap", choices=["auto", "1.2", "1.1"], default="auto")
    p.add_argument("--simular", action="store_true", help="não envia nada; só mostra o que seria enviado")
    p.add_argument("--saida", default="resultados", help="pasta de saída (padrão: resultados)")
    args = p.parse_args()

    if not os.path.exists(args.cnpjs):
        sys.exit(f"Arquivo {args.cnpjs} não encontrado. Copie cnpjs_teste.exemplo.csv para "
                 f"{args.cnpjs} e preencha um CNPJ por UF.")
    cnpjs = ler_cnpjs(args.cnpjs)
    ufs = [u.strip().upper() for u in args.ufs.split(",")] if args.ufs else UFS
    faltando = [u for u in ufs if u not in cnpjs]
    if faltando:
        print(f"Sem CNPJ válido no CSV (serão puladas): {', '.join(faltando)}")
    ufs = [u for u in ufs if u in cnpjs]
    if not ufs:
        sys.exit("Nenhuma UF com CNPJ para testar.")

    # Plano de consultas
    plano = []
    if args.rodada in ("1", "ambas"):
        for uf in ufs:
            plano.append(("1", uf, ENDERECOS.get(uf)))
    if args.rodada in ("2", "ambas"):
        for uf in ufs:
            if ENDERECOS.get(uf) != SVRS:
                plano.append(("2", uf, SVRS))
    n_envios = sum(1 for _, _, url in plano if url)
    print(f"{n_envios} consultas planejadas, uma a cada {args.intervalo:.0f} s.")

    if args.simular:
        for rodada, uf, url in plano:
            print(f"rodada {rodada}  {uf}  {url or '(sem endereço conhecido: não envia)'}")
        corpo, cab = envelope(mensagem(ufs[0], cnpjs[ufs[0]]), "1.2")
        print("\nExemplo de mensagem (SOAP 1.2):")
        print(cab)
        print(corpo)
        return

    if not args.certificado:
        sys.exit("Informe --certificado com o arquivo .pfx (ou use --simular).")

    import requests

    pasta_tmp = tempfile.mkdtemp(prefix="teste_cadastro_")
    try:
        arq_cert, arq_chave = preparar_certificado(args.certificado, pasta_tmp)
        sessao = requests.Session()
        sessao.cert = (arq_cert, arq_chave)
        if args.ca_icp:
            sessao.verify = montar_cadeia(args.ca_icp, pasta_tmp)

        carimbo = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        pasta_saida = pathlib.Path(args.saida)
        (pasta_saida / f"respostas_{carimbo}").mkdir(parents=True, exist_ok=True)
        arq_csv = pasta_saida / f"resultado_{carimbo}.csv"
        resumo = {}
        houve_tls = False

        with open(arq_csv, "w", newline="", encoding="utf-8-sig") as f:
            escritor = csv.DictWriter(f, fieldnames=COLUNAS, delimiter=";")
            escritor.writeheader()
            primeiro = True
            for rodada, uf, url in plano:
                linha = {c: "" for c in COLUNAS}
                linha.update(data_hora=datetime.datetime.now().isoformat(timespec="seconds"),
                             rodada=rodada, uf=uf, cnpj=cnpjs[uf], endereco=url or "")
                if not url:
                    linha["interpretacao"] = "sem endereço conhecido (não enviado)"
                    escritor.writerow(linha)
                    resumo[(rodada, uf)] = linha["interpretacao"]
                    continue
                if not primeiro:
                    time.sleep(args.intervalo)
                primeiro = False

                soap, resp, res = consultar(sessao, url, uf, cnpjs[uf], args)
                if resp["texto"]:
                    (pasta_saida / f"respostas_{carimbo}" / f"rodada{rodada}_{uf}.xml").write_text(
                        resp["texto"], encoding="utf-8")
                # algumas UFs (ex.: GO) repetem a mesma IE várias vezes
                inscr = list({(i.get("IE", ""), i.get("cSit", "")): i
                              for i in res["inscricoes"]}.values())
                linha.update(
                    soap=soap, http=resp["http"], tempo_ms=resp["ms"], cStat=res["cStat"],
                    xMotivo=res["xMotivo"] or res["falha_soap"], ocorrencias=len(res["inscricoes"]),
                    inscricoes=",".join(i.get("IE", "") for i in inscr),
                    situacao=",".join(i.get("cSit", "") for i in inscr),
                    interpretacao=interpretar(res, resp["http"], resp["erro"]),
                    erro=resp["erro"],
                )
                escritor.writerow(linha)
                f.flush()
                resumo[(rodada, uf)] = linha["interpretacao"]
                houve_tls = houve_tls or resp["erro"].startswith("TLS")
                print(f"rodada {rodada}  {uf}  {linha['interpretacao']:<28} "
                      f"cStat={res['cStat'] or '-'}  {linha['xMotivo'][:70]}")
                if res["cStat"] == "656":
                    print("\nRecebido código 656 (consumo indevido). Teste interrompido. "
                          "Espere pelo menos uma hora antes de tentar de novo.")
                    break

        print(f"\nResultado completo: {arq_csv}")
        print(f"Respostas brutas:   {pasta_saida / ('respostas_' + carimbo)}")
        print("\nResumo por UF (rodada 1 = endereço do mapa, rodada 2 = endereço da SVRS):")
        for uf in ufs:
            r1 = resumo.get(("1", uf), "-")
            r2 = resumo.get(("2", uf), "(usa a SVRS na rodada 1)" if ENDERECOS.get(uf) == SVRS else "-")
            print(f"  {uf}: rodada 1: {r1:<38} rodada 2: {r2}")
        if houve_tls and not args.ca_icp:
            print("\nHouve erro de TLS. Muitos servidores das SEFAZ usam certificados da ICP-Brasil, "
                  "que não vêm na cadeia padrão. Baixe as ACs da ICP-Brasil (ver README) e rode de novo "
                  "com --ca-icp.")
    finally:
        shutil.rmtree(pasta_tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
