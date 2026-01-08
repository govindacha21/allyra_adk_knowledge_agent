# Use an official Python runtime as a base image
FROM python:3.11-slim
 
# Set the working directory
WORKDIR /app
 
# Copy and install dependencies
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
 
# Copy the application code
COPY . .
 
# Set Python path to include the app directory
ENV PYTHONPATH=/app
 
# Expose port
EXPOSE 5000
 
# Run the application
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "5000"]
