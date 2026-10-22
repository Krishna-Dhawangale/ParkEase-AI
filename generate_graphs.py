import matplotlib.pyplot as plt
import numpy as np
import os

OUTPUT_DIR = r"C:\Users\ASUS\.gemini\antigravity-ide\brain\9a57d088-f364-42e0-bc5c-282243339644"

# Data
requests = [1, 10, 25, 50, 75, 100]
x = np.arange(len(requests))  # the label locations
width = 0.25  # the width of the bars

avg_latency = [116.0, 80.8, 436.6, 725.7, 766.9, 870.2]
max_latency = [296.2, 274.9, 589.9, 834.3, 906.7, 1053.0]

success = [1, 1, 1, 1, 1, 1]
conflict = [0, 9, 24, 49, 74, 99]
error = [0, 0, 0, 0, 0, 0]

# Graph 1: Average Latency
plt.figure(figsize=(8, 5))
plt.plot(requests, avg_latency, marker='o', linestyle='-', color='b')
plt.title("Concurrent Requests vs Average End-to-End HTTP Latency")
plt.xlabel("Concurrent Requests")
plt.ylabel("Average Latency (ms)")
plt.grid(True, linestyle='--', alpha=0.7)
plt.savefig(os.path.join(OUTPUT_DIR, "graph1_avg_latency.png"))
plt.close()

# Graph 2: Maximum Latency
plt.figure(figsize=(8, 5))
plt.plot(requests, max_latency, marker='s', linestyle='-', color='r')
plt.title("Concurrent Requests vs Maximum End-to-End HTTP Latency")
plt.xlabel("Concurrent Requests")
plt.ylabel("Maximum Latency (ms)")
plt.grid(True, linestyle='--', alpha=0.7)
plt.savefig(os.path.join(OUTPUT_DIR, "graph2_max_latency.png"))
plt.close()

# Graph 3: Grouped Bar Chart for Outcomes
fig, ax = plt.subplots(figsize=(10, 6))
rects1 = ax.bar(x - width, success, width, label='Successful Bookings', color='green')
rects2 = ax.bar(x, conflict, width, label='HTTP 409 Conflict', color='orange')
rects3 = ax.bar(x + width, error, width, label='HTTP 500 Error', color='red')

ax.set_ylabel('Number of Requests')
ax.set_xlabel('Concurrent Requests')
ax.set_title('Concurrent Requests vs HTTP Response Outcomes')
ax.set_xticks(x)
ax.set_xticklabels(requests)
ax.legend()

def autolabel(rects):
    for rect in rects:
        height = rect.get_height()
        if height > 0:
            ax.annotate(f'{int(height)}',
                        xy=(rect.get_x() + rect.get_width() / 2, height),
                        xytext=(0, 3),  # 3 points vertical offset
                        textcoords="offset points",
                        ha='center', va='bottom')

autolabel(rects1)
autolabel(rects2)
autolabel(rects3)

plt.tight_layout()
plt.savefig(os.path.join(OUTPUT_DIR, "graph3_outcomes.png"))
plt.close()

print("Graphs generated successfully.")
