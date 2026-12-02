import json
import logging
import math
import os
from pathlib import Path
from typing import Any

import cohere
from dotenv import dotenv_values


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SUPPORTED_SHAPES = {
    "box", "cone", "cylinder", "dome", "mesh", "sphere", "torus", "wedge",
}
MAX_PARTS = 48
MAX_MESH_VERTICES = 512
MAX_MESH_FACES = 1024
MAX_TOTAL_MESH_VERTICES = 1024
MAX_TOTAL_MESH_FACES = 2048
MIN_GENERATED_MESH_VERTICES = 48
MIN_GENERATED_MESH_FACES = 64
MAX_GENERATION_ATTEMPTS = 2
MAX_POSITION = 10.0
MAX_SIZE = 10.0
MIN_SIZE = 0.05
_logger = logging.getLogger(__name__)


def _provider_config() -> tuple[str | None, str]:
    env_values = dotenv_values(PROJECT_ROOT / ".env")
    api_key = (
        os.environ.get("CohereApiKey")
        or os.environ.get("COHERE_API_KEY")
        or env_values.get("CohereApiKey")
    )
    model = (
        os.environ.get("CohereModel")
        or os.environ.get("COHERE_MODEL")
        or env_values.get("CohereModel")
        or "command-a-03-2025"
    )
    return api_key, model


def validate_mesh_geometry(
    vertices: Any,
    faces: Any,
) -> tuple[list[list[float]], list[list[int]]]:
    if not isinstance(vertices, list) or not 3 <= len(vertices) <= MAX_MESH_VERTICES:
        raise ValueError(
            f"A mesh must contain between 3 and {MAX_MESH_VERTICES} vertices."
        )
    if not isinstance(faces, list) or not 1 <= len(faces) <= MAX_MESH_FACES:
        raise ValueError(
            f"A mesh must contain between 1 and {MAX_MESH_FACES} triangles."
        )

    validated_vertices = []
    for index, vertex in enumerate(vertices, start=1):
        if (
            not isinstance(vertex, list)
            or len(vertex) != 3
            or any(
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or abs(value) > 1
                for value in vertex
            )
        ):
            raise ValueError(
                f"Mesh vertex {index} must have three finite coordinates from -1 to 1."
            )
        validated_vertices.append([float(value) for value in vertex])

    validated_faces = []
    for index, face in enumerate(faces, start=1):
        if (
            not isinstance(face, list)
            or len(face) != 3
            or any(
                isinstance(vertex_index, bool)
                or not isinstance(vertex_index, int)
                or vertex_index < 0
                or vertex_index >= len(validated_vertices)
                for vertex_index in face
            )
            or len(set(face)) != 3
        ):
            raise ValueError(
                f"Mesh face {index} must contain three distinct valid vertex indices."
            )
        a, b, c = (validated_vertices[vertex_index] for vertex_index in face)
        ab = [b[axis] - a[axis] for axis in range(3)]
        ac = [c[axis] - a[axis] for axis in range(3)]
        cross = (
            ab[1] * ac[2] - ab[2] * ac[1],
            ab[2] * ac[0] - ab[0] * ac[2],
            ab[0] * ac[1] - ab[1] * ac[0],
        )
        if sum(component * component for component in cross) <= 1e-12:
            raise ValueError(f"Mesh face {index} has zero area.")
        validated_faces.append(face)

    return validated_vertices, validated_faces


def _validate_generated_parts(response: str) -> list[dict[str, Any]]:
    try:
        design = json.loads(response)
    except json.JSONDecodeError as error:
        raise ValueError("The AI returned invalid JSON for the 3D design.") from error
    if not isinstance(design, dict) or not isinstance(design.get("parts"), list):
        raise ValueError("The AI response must contain a parts list.")
    parts = design["parts"]
    if not 1 <= len(parts) <= MAX_PARTS:
        raise ValueError(f"The AI design must contain between 1 and {MAX_PARTS} parts.")

    validated_parts = []
    total_vertices = 0
    total_faces = 0
    for index, part in enumerate(parts, start=1):
        if not isinstance(part, dict):
            raise ValueError(f"AI-generated part {index} must be an object.")
        name = part.get("name")
        shape = part.get("shape")
        position = part.get("position")
        size = part.get("size")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"AI-generated part {index} needs a name.")
        if not isinstance(shape, str) or shape not in SUPPORTED_SHAPES:
            raise ValueError(
                f"AI-generated part {index} has an unsupported shape; "
                f"use one of {', '.join(sorted(SUPPORTED_SHAPES))}."
            )
        if (
            not isinstance(position, list)
            or not isinstance(size, list)
            or len(position) != 3
            or len(size) != 3
            or any(
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or isinstance(value, float) and not math.isfinite(value)
                for value in position + size
            )
        ):
            raise ValueError(
                f"AI-generated part {index} needs three finite position and size values."
            )
        if any(abs(value) > MAX_POSITION for value in position):
            raise ValueError(
                f"AI-generated part {index} is outside the supported design bounds."
            )
        if any(value < MIN_SIZE or value > MAX_SIZE for value in size):
            raise ValueError(
                f"AI-generated part {index} has a size outside the supported range."
            )
        validated_part = {
            "name": name.strip()[:80],
            "shape": shape,
            "position": position,
            "size": size,
        }
        if shape == "mesh":
            vertices, faces = validate_mesh_geometry(
                part.get("vertices"),
                part.get("faces"),
            )
            total_vertices += len(vertices)
            total_faces += len(faces)
            if (
                total_vertices > MAX_TOTAL_MESH_VERTICES
                or total_faces > MAX_TOTAL_MESH_FACES
            ):
                raise ValueError("The AI mesh exceeds the supported geometry limits.")
            validated_part["vertices"] = vertices
            validated_part["faces"] = faces
        validated_parts.append(validated_part)
    return validated_parts


def _validate_generated_response(completion: Any) -> list[dict[str, Any]]:
    try:
        response = completion.message.content[0].text
    except (AttributeError, IndexError, TypeError) as error:
        raise ValueError("Cohere returned an invalid 3D design response.") from error
    if not isinstance(response, str) or not response.strip():
        raise ValueError("Cohere returned an empty 3D design response.")

    parts = _validate_generated_parts(response)
    if any(part["shape"] != "mesh" for part in parts):
        raise ValueError(
            "Cohere returned primitive geometry instead of a triangle mesh."
        )
    if (
        sum(len(part["vertices"]) for part in parts)
        < MIN_GENERATED_MESH_VERTICES
        or sum(len(part["faces"]) for part in parts)
        < MIN_GENERATED_MESH_FACES
    ):
        raise ValueError(
            "Cohere returned too little mesh geometry for a detailed model."
        )
    return parts


def generate_design_parts(prompt: str) -> list[dict[str, Any]]:
    api_key, model = _provider_config()
    if not api_key:
        raise RuntimeError(
            "AI 3D generation requires CohereApiKey in .env or COHERE_API_KEY "
            "in the environment."
        )

    system_prompt = (
        "Generate an actual low-poly 3D triangle mesh that resembles the user's "
        "requested object. Do not build it from or return boxes, spheres, "
        "cylinders, or other primitive placeholders. Return only a JSON object "
        "with a 'parts' array containing 1 to 5 named mesh components. Each "
        "component must have exactly these fields: 'name', 'shape' (always "
        "'mesh'), 'position' ([x, y, z]), 'size' ([width, depth, height]), "
        "'vertices' (an array of [x, y, z] points), and 'faces' (an array of "
        "triangles, each containing three zero-based vertex indices). Vertices "
        "are local normalized coordinates from -1 to 1, with +Z up and the "
        "object front toward -Y, and are scaled by the component size around "
        "its position. Keep every position coordinate "
        "between -10 and 10 and every size between 0.05 and 10. Use 48 to 160 "
        "vertices and 64 to 300 triangles across the whole object. Make surfaces "
        "smooth-looking with enough vertices to describe the actual silhouette; "
        "use separate mesh components for distinct features when useful. Faces "
        "must reference existing vertices, have no repeated index, and be wound "
        "consistently. Do not omit signature openings, contours, appendages, or "
        "hardware. For a helmet, model the curved shell, real face opening, "
        "visor, side ear pieces, chin strap, vents, and fasteners as geometry; "
        "a sphere with a box is not a helmet. Match the requested item's "
        "proportions and recognizable details rather than returning a generic "
        "shape. Colors and materials are not supported."
    )
    client = cohere.ClientV2(
        api_key=api_key,
        timeout=45,
        max_retries=0,
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": prompt.strip()},
    ]
    for attempt in range(MAX_GENERATION_ATTEMPTS):
        try:
            completion = client.chat(
                model=model,
                messages=messages,
                response_format={"type": "json_object"},
                max_tokens=8000,
                temperature=0.2,
            )
        except TypeError as error:
            _logger.exception(
                "The installed Cohere SDK is incompatible with 3D generation."
            )
            raise RuntimeError(
                "The installed Cohere SDK is incompatible with 3D generation. "
                "Update dependencies with `python -m pip install -r requirements.txt`, "
                "then restart AIKO."
            ) from error
        except Exception as error:
            _logger.exception("AI 3D design generation request failed.")
            status_code = getattr(error, "status_code", None)
            if status_code == 401:
                message = "Cohere rejected its API key. Check your Cohere credentials."
            elif status_code == 403:
                message = "The configured Cohere model is not available to this account."
            elif status_code == 404:
                message = f"The configured Cohere model ({model}) is unavailable."
            elif status_code == 429:
                message = "The Cohere quota or rate limit was reached. Try again later."
            else:
                message = (
                    f"The Cohere 3D design request failed ({type(error).__name__}). "
                    "Check the connection and Cohere configuration."
                )
            raise RuntimeError(message) from error

        try:
            return _validate_generated_response(completion)
        except ValueError as error:
            validation_error = error

        if attempt + 1 == MAX_GENERATION_ATTEMPTS:
            raise ValueError(
                "Cohere could not produce a valid detailed 3D mesh after "
                f"{MAX_GENERATION_ATTEMPTS} attempts: {validation_error}"
            ) from validation_error
        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": (
                    f"{prompt.strip()}\n\n"
                    "Your previous response was rejected: "
                    f"{validation_error} Regenerate the entire design. Return only valid "
                    "JSON with mesh components, valid triangle indices, at "
                    "least 48 total vertices and 64 total faces, and no "
                    "primitive-only parts."
                ),
            },
        ]
    raise RuntimeError("3D design generation ended unexpectedly.")
