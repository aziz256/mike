"""
Documents router — upload, list, get, delete.
POST /documents/upload   multipart file upload
GET  /documents          list all documents
GET  /documents/{id}     get single document metadata
DELETE /documents/{id}   delete document
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse

from lib import db

router = APIRouter(prefix="/documents", tags=["documents"])

ALLOWED_TYPES = {"pdf", "docx", "doc"}


def _file_type(filename: str) -> str:
    return Path(filename).suffix.lstrip(".").lower()


@router.post("/upload")
async def upload_document(file: UploadFile = File(...)):
    filename = file.filename or "upload"
    ft = _file_type(filename)
    if ft not in ALLOWED_TYPES:
        raise HTTPException(status_code=400, detail=f"Unsupported file type: {ft}. Allowed: {ALLOWED_TYPES}")

    contents = await file.read()
    doc = db.create_document(filename=filename, file_type=ft, file_bytes=contents)
    return JSONResponse(content=doc, status_code=201)


@router.get("")
def list_documents_route():
    return db.list_documents()


@router.get("/{doc_id}")
def get_document_route(doc_id: str):
    doc = db.get_document(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


@router.delete("/{doc_id}", status_code=204)
def delete_document_route(doc_id: str):
    doc = db.get_document(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    db.delete_document(doc_id)
