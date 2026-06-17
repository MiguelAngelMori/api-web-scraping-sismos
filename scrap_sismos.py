import json
import uuid
from decimal import Decimal

import requests
import boto3

# Endpoint JSON interno del IGP con los sismos reportados del anio 2026
# (descubierto con las DevTools del navegador: pestania Network -> Fetch/XHR)
DATA_URL = "https://ultimosismo.igp.gob.pe/api/ultimo-sismo/ajaxb/2026"

# Nombre de la tabla DynamoDB (se crea desde serverless.yml)
TABLE_NAME = "TablaSismos"

# Algunos servidores rechazan peticiones que no parezcan de un navegador
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}


def lambda_handler(event, context):
    # 1) Descargar los datos del IGP
    response = requests.get(DATA_URL, headers=HEADERS, timeout=20)
    if response.status_code != 200:
        return {
            "statusCode": response.status_code,
            "body": "Error al acceder a los datos del IGP",
        }

    # 2) Convertir a JSON. parse_float=Decimal por compatibilidad con DynamoDB
    #    (DynamoDB no acepta el tipo float de Python).
    sismos = json.loads(response.text, parse_float=Decimal)
    if not sismos:
        return {"statusCode": 404, "body": "No se encontraron sismos"}

    # 3) El IGP devuelve los sismos del MAS ANTIGUO al MAS RECIENTE.
    #    Ordenamos por numero de reporte de forma descendente y nos quedamos
    #    con los 10 ULTIMOS (los mas recientes), que es lo que pide el ejercicio.
    sismos.sort(key=lambda s: s.get("numero_reporte", 0), reverse=True)
    ultimos = sismos[:10]

    # 4) Conexion a la tabla DynamoDB
    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table(TABLE_NAME)

    # 5) Vaciar la tabla antes de insertar (igual que el ejemplo de Bomberos)
    scan = table.scan()
    with table.batch_writer() as batch:
        for item in scan["Items"]:
            batch.delete_item(Key={"id": item["id"]})

    # 6) Insertar los 10 sismos mas recientes
    insertados = []
    for i, s in enumerate(ultimos, start=1):
        item = {
            "id": str(uuid.uuid4()),       # ID unico (clave primaria)
            "#": i,
            "codigo": s.get("codigo"),
            "fecha_local": s.get("fecha_local"),
            "hora_local": s.get("hora_local"),
            "fecha_utc": s.get("fecha_utc"),
            "hora_utc": s.get("hora_utc"),
            "latitud": s.get("latitud"),
            "longitud": s.get("longitud"),
            "magnitud": s.get("magnitud"),
            "profundidad": s.get("profundidad"),
            "referencia": s.get("referencia"),
            "intensidad": s.get("intensidad"),
            "reporte_pdf": s.get("reporte_acelerometrico_pdf"),
        }
        table.put_item(Item=item)
        insertados.append(item)

    # 7) Responder (default=str para serializar posibles valores Decimal)
    return {
        "statusCode": 200,
        "headers": {"Access-Control-Allow-Origin": "*"},
        "body": json.dumps(insertados, ensure_ascii=False, default=str),
    }
