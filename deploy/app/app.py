import os
import requests
import asyncio
import json
from fastapi import FastAPI, HTTPException

app = FastAPI(
    title=os.getenv("FASTAPI_APP_NAME", "NPX AGENT API"),
    description=os.getenv("FASTAPI_APP_DESCRIPTION", "API for NPX Agent"),
    version=os.getenv("FASTAPI_APP_VERSION", "1.0.0")
)

MAGE_URL = os.getenv("MAGE_BASE_URL", "http://localhost:6789")


def read_json_file(file_path: str) -> dict:
    """
    Read a JSON file and return its contents as a dictionary.
    """
    try:
        current_dir = os.path.dirname(os.path.abspath(__file__))
        file_path = os.path.join(current_dir, file_path)
        
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error reading JSON file: {e}")


def trigger_pipeline(pipeline_name: str, payload: dict = None) -> int:
    """
    Trigger a Mage pipeline run with optional payload.
    Returns the pipeline run_id.
    """

    agents = read_json_file("agents.json").get("agents", [])
    agent = next((a for a in agents if a["id"] == pipeline_name), None)
    if not agent:
        raise HTTPException(status_code=404, detail=f"Agent not found: {pipeline_name}")
    
    PIPELINE_SCHEDULE_ID = agent["schedule"]
    PIPELINE_TOKEN = agent["token"]

    TRIGGER_URL = f"{MAGE_URL}/api/pipeline_schedules/{PIPELINE_SCHEDULE_ID}/pipeline_runs/{PIPELINE_TOKEN}"
    HEADERS = {"Content-Type": "application/json"}

    response = requests.post(TRIGGER_URL, headers=HEADERS, json=payload or {})

    if response.status_code != 200:
        raise HTTPException(status_code=response.status_code, detail=f"Failed to trigger pipeline: {response.text}")

    run_id = response.json()["pipeline_run"]["id"]

    return run_id


def get_pipeline_status(run_id: int) -> str:
    """
    Get status of a specific pipeline run.
    """
    HEADERS = {"Content-Type": "application/json"}
    PIPELINE_RUN_URL = f"{MAGE_URL}/api/pipeline_runs/{run_id}"

    response = requests.get(PIPELINE_RUN_URL, headers=HEADERS)
    if response.status_code != 200:
        raise HTTPException(status_code=response.status_code, detail=f"Failed to get status: {response.text}")

    return response.json()["pipeline_run"]["status"]


def get_pipeline_output(pipeline_name: str, run_id: int) -> dict:
    """
    Get outputs from the last block of a specific pipeline run.
    """
    HEADERS = {"Content-Type": "application/json"}
    BLOCKS_URL = f"{MAGE_URL}/api/pipelines/{pipeline_name}/blocks"

    blocks_response = requests.get(BLOCKS_URL, headers=HEADERS)
    if blocks_response.status_code != 200:
        raise HTTPException(status_code=blocks_response.status_code, detail=f"Failed to get blocks: {blocks_response.text}")

    # last block UUID
    OUTPUT_BLOCK_UUID = blocks_response.json()["blocks"][-1]["uuid"]

    # get block run output
    OUTPUT_BLOCK_URL = f"{MAGE_URL}/api/pipeline_runs/{run_id}/blocks/{OUTPUT_BLOCK_UUID}"
    output_block_response = requests.get(OUTPUT_BLOCK_URL, headers=HEADERS)
    if output_block_response.status_code != 200:
        raise HTTPException(status_code=output_block_response.status_code, detail=f"Failed to get block output: {output_block_response.text}")

    outputs = output_block_response.json()["block_run"]["outputs"]

    mapped_output = {}
    for output in outputs:
        sample_data = output.get("sample_data", {})
        columns = sample_data.get("columns", [])
        rows = sample_data.get("rows", [])
        mapped_output = {col: [row[idx] for row in rows] for idx, col in enumerate(columns)}

    return {k: v[0] if isinstance(v, list) and len(v) == 1 else v for k, v in mapped_output.items()}


async def wait_for_completion(pipeline_name: str, run_id: int) -> dict:
    """
    Poll Mage until the run completes, then return output.
    """
    while True:
        status = get_pipeline_status(run_id)
        print(f"Pipeline '{pipeline_name}' status: {status}")
        if status == "completed":
            return get_pipeline_output(pipeline_name, run_id)
        elif status == "failed":
            raise HTTPException(status_code=500, detail="Pipeline run failed")
        await asyncio.sleep(5)  # poll every 5s


@app.post("/run/{pipeline_name}")
async def run_pipeline(pipeline_name: str, payload: dict = None):
    """
    Trigger a pipeline and return its final output once completed.
    """
    run_id = trigger_pipeline(pipeline_name, payload)
    output = await wait_for_completion(pipeline_name, run_id)
    return {"run_id": run_id, "status": "completed", "output": output}

