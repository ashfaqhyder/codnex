"""Process entry point for the project-local Windows launcher."""
import os
import sys
from pathlib import Path

if __name__ == "__main__":
    role, mode = sys.argv[1:]
    root = Path(__file__).resolve().parent
    os.chdir(root)
    gpu = mode == "gpu"
    port = 8001 if gpu else 8000
    if role == "api":
        import uvicorn
        model = root / "models" / "defect_classifier_gpu_smoke"
        if not gpu or not model.is_dir():
            model = root / "models" / "defect_classifier"
        os.environ["CODE_QUALITY_MODEL_DIR"] = str(model)
        os.environ["QUALITY_DEVICE"] = "cuda:0" if gpu else "cpu"
        uvicorn.run("service:app", host="127.0.0.1", port=port)
    elif role == "dashboard":
        from streamlit.web.cli import main
        os.environ["QUALITY_API"] = f"http://127.0.0.1:{port}"
        sys.argv = ["streamlit", "run", str(root / "dashboard.py"), "--server.address=127.0.0.1",
                    f"--server.port={8502 if gpu else 8501}", "--server.headless=true"]
        sys.exit(main())
