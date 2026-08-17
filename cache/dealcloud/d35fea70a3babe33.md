<!-- source_url: https://api.docs.dealcloud.com/docs -->
<!-- http_status: 200 -->
<!-- fetched_at: 2026-08-17T12:49:30Z -->
<!-- fetcher: httpx+trafilatura -->
<!-- sha256: c29fc007901d75ca0cac9d366bfb03190a3ed5b4e769acc4fdeaaf2220c52c41 -->

Docs
Welcome to the DealCloud API Docs! This site provides a comprehensive overview of our REST APIs, their capabilities, and available endpoints. Whether you're building custom integrations, automating workflows, or exploring advanced use cases, you'll find detailed guidance, examples, and best practices throughout. To dive into sample implementations, visit the [Guides](https://api.docs.dealcloud.com/guides) section.
How to Run Examples
Most examples use HTTP requests, making them accessible regardless of your programming language. You do not need to be an expert in HTTP to follow along, but you may pick up some basics through the examples. To try out the examples, you can use tools like Swagger, Postman, VSCode, or any other tool that supports HTTP requests.
Swagger
Each DealCloud site provides an interactive Swagger page for testing API calls. Replace {{host}} with your site’s domain (e.g. example.dealcloud.com).
https://{{host}}/swagger
Postman
Postman can consume the Swagger/OpenAPI spec file exposed at
https://{host}/swagger/current
VSCode Configuration
VSCode requires the [REST Client plugin (opens in a new tab)](https://marketplace.visualstudio.com/items?itemName=humao.rest-client)
Overview of Functional APIs
Our APIs are organized into functional areas. Each area includes multiple endpoints designed to help you perform specific tasks related to that category.
[Authentication](https://api.docs.dealcloud.com/docs/token) – Provides tokens for use with all other APIs.
[User Management](https://api.docs.dealcloud.com/docs/management) – Endpoints for managing users.
[Schema](https://api.docs.dealcloud.com/docs/schema) – Endpoints to help you understand your site's structure.
[Data](https://api.docs.dealcloud.com/docs/data) – Endpoints for manipulating site data.
[Backups](https://api.docs.dealcloud.com/docs/backups) – Endpoints for generating backup exports.
[Publications](https://api.docs.dealcloud.com/docs/publications) – Endpoints for working with real-time event APIs.
[Relationship Intelligence](https://api.docs.dealcloud.com/docs/relintel) – Import data points for Relationship Intelligence.