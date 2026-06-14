import json
import uuid
from decimal import Decimal

import requests
import boto3
from bs4 import BeautifulSoup

# ============================================================
#  PASO IMPORTANTE:
#  Pega aqui el endpoint que descubras en las DevTools del
#  navegador (F12 -> pestania Network -> filtro Fetch/XHR).
#  Es la URL que devuelve los SISMOS en JSON, NO la URL de la
#  pagina web que ves en el navegador.
# ============================================================
DATA_URL = "PEGA_AQUI_EL_ENDPOINT_DEL_IGP"

# Nombre de la tabla DynamoDB (se crea desde serverless.yml)
TABLE_NAME = "TablaSismos"

# Muchos servidores rechazan peticiones que no parezcan de un navegador.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}


def _extraer_lista(data):
    """Encuentra la lista de sismos sin importar como venga envuelto el JSON.
    A veces la lista esta al primer nivel; a veces dentro de una clave."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for clave in ("data", "results", "items", "features",
                      "sismos", "reportes", "rows", "registros"):
            if isinstance(data.get(clave), list):
                return data[clave]
        # Si ninguna clave conocida coincide, usa la primera lista que aparezca
        for valor in data.values():
            if isinstance(valor, list):
                return valor
    return []


def _parsear_tabla_html(html):
    """Plan B: si el endpoint devolviera una tabla HTML en vez de JSON."""
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table")
    if not table:
        return []
    headers = [th.get_text(strip=True) for th in table.find_all("th")]
    filas = []
    for tr in table.find_all("tr")[1:]:        # Omitir la fila de encabezado
        celdas = tr.find_all("td")
        if not celdas:
            continue
        fila = {}
        for i, celda in enumerate(celdas):
            nombre = headers[i] if i < len(headers) else f"col_{i}"
            fila[nombre] = celda.get_text(strip=True)
        filas.append(fila)
    return filas


def lambda_handler(event, context):
    # 1) Descargar los datos del IGP
    response = requests.get(DATA_URL, headers=HEADERS, timeout=20)
    if response.status_code != 200:
        return {
            "statusCode": response.status_code,
            "body": "Error al acceder a los datos del IGP",
        }

    # 2) Intentar leer como JSON; si falla, tratar como tabla HTML.
    #    parse_float=Decimal es OBLIGATORIO: DynamoDB no acepta el tipo float
    #    de Python (la magnitud, latitud, longitud, etc. son decimales).
    try:
        data = json.loads(response.text, parse_float=Decimal)
        sismos = _extraer_lista(data)
    except json.JSONDecodeError:
        sismos = _parsear_tabla_html(response.text)

    if not sismos:
        return {
            "statusCode": 404,
            "body": "No se encontraron sismos en la respuesta del IGP",
        }

    # 3) Quedarnos solo con los 10 ultimos sismos
    sismos = sismos[:10]

    # 4) Conexion a la tabla DynamoDB
    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table(TABLE_NAME)

    # 5) Vaciar la tabla antes de insertar (igual que el ejemplo de Bomberos)
    scan = table.scan()
    with table.batch_writer() as batch:
        for item in scan["Items"]:
            batch.delete_item(Key={"id": item["id"]})

    # 6) Insertar los nuevos sismos
    insertados = []
    for i, sismo in enumerate(sismos, start=1):
        item = dict(sismo) if isinstance(sismo, dict) else {"valor": sismo}
        item["#"] = i
        item["id"] = str(uuid.uuid4())   # ID unico para la clave primaria
        table.put_item(Item=item)
        insertados.append(item)

    # 7) Responder. default=str permite serializar los valores Decimal.
    return {
        "statusCode": 200,
        "headers": {"Access-Control-Allow-Origin": "*"},
        "body": json.dumps(insertados, ensure_ascii=False, default=str),
    }
