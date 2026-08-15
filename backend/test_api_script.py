import requests
import time

def test_api():
    print("Testing the API with a bounding box in Edo State...")
    # Start coordinates within Edo state: 5.62, 6.33
    bbox = [5.6, 6.3, 5.65, 6.35]
    
    url = "http://localhost:8000/analyze"
    params = {
        "minLon": bbox[0],
        "minLat": bbox[1],
        "maxLon": bbox[2],
        "maxLat": bbox[3],
        "amenity": "hospital"
    }
    
    start = time.time()
    try:
        response = requests.get(url, params=params)
        response.raise_for_status()
        end = time.time()
        
        data = response.json()
        print(f"Success! Request took {end - start:.2f} seconds.")
        print(f"Data keys: {data.keys()}")
        if "score" in data:
            print(f"Score: {data['score']}")
    except Exception as e:
        print(f"Error testing API: {e}")
        if 'response' in locals() and hasattr(response, 'text'):
            print(f"Response: {response.text}")

if __name__ == "__main__":
    test_api()
