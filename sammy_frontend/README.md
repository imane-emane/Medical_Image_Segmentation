# Frontend

Plain HTML, CSS and JavaScript (no build step).

## Pages
- `index.html`: upload an image, see the overlay (opacity slider) and area/volume
- `history.html`: list of past predictions

## Configuration
Edit `config.js`:
- `API_BASE`: backend url (default `http://localhost:8000`)
- `USE_MOCK`: `true` to test the UI without the backend

## Run locally
```
cd frontend
python -m http.server 5500
```
Open http://localhost:5500 (the backend must allow CORS for this origin).

## Run with Docker
```
docker build -t frontend .
docker run -p 5500:80 frontend
```
Open http://localhost:5500

## Expected backend API
- `POST /upload` (form-data `file`) -> `{ "image_id": 1 }`
- `POST /predict` (`{ "image_id": 1 }`) -> `{ "mask_url": "...", "area": 12.5, "volume": 40.2 }`
- `GET /history` -> `[{ "id", "image_url", "mask_url", "area", "volume", "created_at" }]`
