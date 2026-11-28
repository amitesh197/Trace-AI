"""Document loaders and splitters (LangChain interfaces).

  PDFLoader       reads a PDF page by page (pypdf) -> LangChain Documents
  TextFileLoader  reads .md / .txt files
  CSVRowLoader    reads a CSV, one Document per row (used for bulk question files)
  load_rule_documents(folder) loads every rule document and splits it into chunks with
  RecursiveCharacterTextSplitter, ready for the ChromaDB rules knowledge base.
"""
import csv
import io
import os
import re
from typing import Iterator

from langchain_core.document_loaders import BaseLoader
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter


class PDFLoader(BaseLoader):
    def __init__(self, path_or_bytes, source: str = ""):
        self.data, self.source = path_or_bytes, source or (path_or_bytes if isinstance(path_or_bytes, str) else "upload.pdf")

    def lazy_load(self) -> Iterator[Document]:
        from pypdf import PdfReader
        reader = PdfReader(self.data if isinstance(self.data, str) else io.BytesIO(self.data))
        for i, page in enumerate(reader.pages, 1):
            yield Document(page_content=page.extract_text() or "", metadata={"source": self.source, "page": i})


class TextFileLoader(BaseLoader):
    def __init__(self, path: str):
        self.path = path

    def lazy_load(self) -> Iterator[Document]:
        with open(self.path, encoding="utf-8") as f:
            text = f.read()
        meta = {"source": os.path.basename(self.path)}
        m = re.match(r"^---\n(.*?)\n---\n", text, flags=re.S)   # optional front matter: quarter, teams, title
        if m:
            for line in m.group(1).splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip()
            text = text[m.end():]
        yield Document(page_content=text, metadata=meta)


class CSVRowLoader(BaseLoader):
    def __init__(self, data: bytes | str, source: str = "upload.csv"):
        self.data, self.source = data, source

    def lazy_load(self) -> Iterator[Document]:
        text = self.data.decode("utf-8-sig", errors="replace") if isinstance(self.data, bytes) else self.data
        for i, row in enumerate(csv.DictReader(io.StringIO(text)), 1):
            yield Document(page_content=" ".join(f"{k}: {v}" for k, v in row.items() if v), metadata={"source": self.source, "row": i, **row})


SPLITTER = RecursiveCharacterTextSplitter(chunk_size=900, chunk_overlap=120, separators=["\n## ", "\n### ", "\n\n", "\n", ". "])


def load_rule_documents(folder: str) -> list[Document]:
    docs = []
    for fn in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        p = os.path.join(folder, fn)
        if fn.lower().endswith((".md", ".txt")):
            docs += TextFileLoader(p).load()
        elif fn.lower().endswith(".pdf"):
            docs += PDFLoader(p).load()
    return SPLITTER.split_documents(docs)
