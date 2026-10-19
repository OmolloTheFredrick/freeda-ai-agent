import subprocess

model = "opencode/deepseek-v4.1-flash-free"
prompt = "What is my name?"

result = subprocess.run(
    ["opencode", "run", "--model", model, prompt],
    capture_output=True,
    text=True
)

print("returncode:", result.returncode)
print("stdout:", result.stdout)
print("stderr:", result.stderr)