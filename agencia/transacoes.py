"""Mostra, para cada agência, as transações 2PC que ela conhece e em que estado
estão (Sprint 4, Parte E), e também as sagas (funcionalidade adicional).
Rode dentro de agencia/, com o mesmo TOKEN_INTERNO das agências:

    TOKEN_INTERNO=troque-este-segredo python transacoes.py
"""

import requests

from app import config


def main() -> None:
    if not config.TOKEN_INTERNO:
        raise SystemExit("Defina TOKEN_INTERNO com o mesmo segredo das agências.")
    for agencia in config.AGENCIAS:
        print(f"\n=== Agência {agencia['id']} ({agencia['url']}) ===")
        try:
            resposta = requests.get(
                f"{agencia['url']}/2pc/transacoes", headers={"x-token-interno": config.TOKEN_INTERNO}, timeout=2
            )
        except requests.exceptions.RequestException:
            print("  fora do ar")
            continue
        if not resposta.ok:
            print(f"  resposta {resposta.status_code} (token interno correto?)")
            continue
        dados = resposta.json()
        print(f"  vetor atual: {dados['vetor']}")
        for c in dados["coordenacoes"]:
            votos = ", ".join(f"ag{p['agencia']}={p['voto'] or '?'}{'' if p['confirmou'] else ' (sem confirmação)'}" for p in c["participantes"])
            print(
                f"  [coordenador]  {c['txId'][:8]} {c['idOrigem']}->{c['idDestino']} valor {c['valor']} "
                f"estado={c['estado']} decisao={c['decisao']}  votos: {votos}"
            )
        for p in dados["participacoes"]:
            op = p["operacao"]
            motivo = f" ({p['motivo']})" if p.get("motivo") else ""
            print(
                f"  [participante] {p['txId'][:8]} {op['tipo']:7} conta {op['idConta']} valor {op['valor']} "
                f"estado={p['estado']} coordenador={p['coordenador']}{motivo}"
            )
        sagas = requests.get(
            f"{agencia['url']}/saga/sagas", headers={"x-token-interno": config.TOKEN_INTERNO}, timeout=2
        ).json()
        for sg in sagas["sagas"]:
            motivo = f" ({sg['motivo']})" if sg.get("motivo") else ""
            print(f"  [saga/orquestrador] {sg['sagaId'][:8]} {sg['idOrigem']}->{sg['idDestino']} valor {sg['valor']} estado={sg['estado']}{motivo}")
        for ps in sagas["passos"]:
            print(f"  [saga/passo] {ps['sagaId'][:8]} {ps['passo']:8} conta {ps['idConta']} valor {ps['valor']} {'aplicado' if ps['ok'] else 'recusado'}")
        if not (dados["coordenacoes"] or dados["participacoes"] or sagas["sagas"] or sagas["passos"]):
            print("  (nenhuma transação)")


if __name__ == "__main__":
    main()
