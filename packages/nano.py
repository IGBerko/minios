```python
def main(args, stdin, os_api):
    if not args:
        return "Usage: nano <filename>"

    path = args[0]

    try:
        content = os_api.vfs.read(
            path,
            os_api.cwd,
            os_api.user
        )
    except Exception:
        content = ""

    if content is None:
        content = ""

    if not isinstance(content, str):
        content = str(content)

    print(f"\nMiniOS Nano - {path}")
    print("─" * 50)
    print("Current content:")
    print(content if content else "[Empty file]")
    print("─" * 50)
    print("Enter new file content.")
    print("Type a single '.' on a new line to save.")
    print("")

    lines = []

    try:
        while True:
            line = input()

            if line == ".":
                break

            lines.append(line)

        new_content = "\n".join(lines)

        os_api.vfs.write(
            path,
            new_content,
            os_api.cwd,
            os_api.user
        )

        return f"[nano] Saved: {path}"

    except KeyboardInterrupt:
        return "\n[nano] Editing cancelled."
    except Exception as error:
        return f"[nano] Error: {error}"
```
