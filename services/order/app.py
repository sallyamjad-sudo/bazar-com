from flask import Flask, jsonify

try:
    from .database import init_db
except ImportError:
    from database import init_db

app = Flask(__name__)

init_db()


@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "service": "order",
        "status": "healthy"
    }), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5002, debug=False)