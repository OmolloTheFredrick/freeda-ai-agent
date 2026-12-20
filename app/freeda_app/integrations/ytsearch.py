
#!/usr/bin/env python3

import json
import yt_dlp


def search_videos(query: str, limit: int = 10) -> list[dict]:
    """Search YouTube, print all video attributes, and return the results."""

    options = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "ignoreerrors": True,
    }

    videos = []

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            results = ydl.extract_info(
                f"ytsearch{limit}:{query}",
                download=False,
            )

        if not results:
            print("No results found.")
            return videos

        for index, entry in enumerate(results.get("entries") or [], start=1):
            if entry is None:
                continue

            # Preserve every attribute returned by yt-dlp.
            video = dict(entry)
            videos.append(video)

            print(f"\n{'=' * 100}")
            print(f"VIDEO {index}: {video.get('title', 'Unknown title')}")
            print("=" * 100)

            for attribute, value in video.items():
                print(f"\n{attribute}:")
                print(json.dumps(
                    value,
                    indent=2,
                    ensure_ascii=False,
                    default=str,
                ))

        print(f"\n{'=' * 100}")
        print(f"Total videos returned: {len(videos)}")

    except Exception as exc:
        print(f"Search failed: {exc}")

    return videos


if __name__ == "__main__":
    query = input("Enter YouTube search query: ").strip()

    if query:
        videos = search_videos(query, limit=10)

        # Example: access all attributes of the first video.
        if videos:
            print("\nFirst video's available attributes:")
            print(list(videos[0].keys()))

            # Example: retrieve its direct webpage URL.
            print("\nWebpage URL:", videos[0].get("webpage_url"))
    else:
        print("Search query cannot be empty.")
