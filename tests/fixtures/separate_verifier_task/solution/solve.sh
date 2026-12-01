#!/bin/bash
sed -i 's/VALUE = 1/VALUE = 2/' /app/app.py
echo new > /app/newfile.txt
# Only visible to the verifier if it shared this container; separate mode must not see it.
echo agent > /tmp/agent_only
