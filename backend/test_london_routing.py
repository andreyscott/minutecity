import urllib.request
import json
import time

def test_api():
    print("Testing the API with a bounding box in London...")
    url = "http://localhost:8000/analyze"
    data = {
        "bbox": [-0.15, 51.48, -0.05, 51.53],
        "amenity": "hospital",
        "walk_minutes": 15,
        "walking_speed_kmh": 5.0
    }
    
    start = time.time()
    try:
        req = urllib.request.Request(
            url, 
            data=json.dumps(data).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
            method='POST'
        )
        with urllib.request.urlopen(req) as response:
            result = json.loads(response.read().decode())
            end = time.time()
            print(f"Success! Request took {end - start:.3f} seconds.")
            print(f"Cached: {result.get('cached')}")
            print(f"Score: {result.get('score')}")
    except Exception as e:
        print(f"Error testing API: {e}")

if __name__ == "__main__":
    test_api()
