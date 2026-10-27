# Bazar.com

A multi-tier online bookstore developed for the Distributed and Operating Systems (DOS) course, Fall 2026.

## Project Overview

Bazar.com is a distributed bookstore application built using a microservices architecture.

The system consists of three independent services:

- Frontend Service: Handles client requests for searching, viewing book information, and purchasing books.
- Catalog Service: Manages book information, prices, categories, and inventory.
- Order Service: Processes purchases, checks availability, and records orders.

## Technology Stack

- Python 3.12
- Flask
- SQLite
- REST APIs
- Docker and Docker Compose
- Git and GitHub

## Project Structure

- `services/frontend/` - Frontend microservice
- `services/catalog/` - Catalog microservice
- `services/order/` - Order microservice
- `tests/` - Application tests
- `docs/` - Documentation, design report, and execution output
- `docker-compose.yml` - Multi-container configuration

## Development Workflow

Development follows a feature-branch workflow.

Each feature is developed on a separate branch, committed with descriptive messages, and integrated into the main branch through a pull request.

## Project Status

Part 1 - Initial project setup and development.

## Course

Distributed and Operating Systems - Fall 2026
