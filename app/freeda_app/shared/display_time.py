#!/usr/bin/env python3
"""Simple script to display the current local time."""

from datetime import datetime

def main():
    # Get the current local time
    now = datetime.now()
    
    # Format and display the time
    print(f"Current local time: {now.strftime('%H:%M:%S')}")
    print(f"Date: {now.strftime('%Y-%m-%d')}")
    print(f"Full datetime: {now.strftime('%Y-%m-%d %H:%M:%S')}")
    
    # Optional: Show timezone info
    # import pytz
    # your_tz = pytz.timezone('Your/Timezone')
    # local_time = datetime.now(your_tz)
    # print(f"Time in your timezone: {local_time.strftime('%H:%M:%S')}")

if __name__ == "__main__":
    main()