<!-- source_url: https://developer.bigcommerce.com/docs/api -->
<!-- http_status: 200 -->
<!-- fetched_at: 2026-08-17T12:50:20Z -->
<!-- fetcher: httpx+trafilatura -->
<!-- sha256: 2fda4cf702087a4889074b44a80c81dfe0e700a5a48f971c02f87060b5697043 -->

About Our APIs
The BigCommerce suite of APIs empowers you to create apps, automate store processes, and build headless ecommerce solutions.
If you’re new to building BigCommerce apps, we recommend that you start by exploring the [App Marketplace](https://www.bigcommerce.com/apps/) to get a feel for what’s possible.
When you’re ready to play with our APIs, check out the [API Request Quick Start](https://developer.bigcommerce.com/developer/docs/overview/quick-start).
Available APIs
BigCommerce has several APIs that let you manage store data, authenticate customers, make client-side queries for product information, and more.
You can download generated OpenAPI specification files for API references in JSON or YAML. For details, see [OpenAPI Specifications](https://developer.bigcommerce.com/developer/api-reference/openapi-specifications).
REST Store Management APIs
BigCommerce’s Store Management and Payment APIs (for example, the [Catalog API](https://developer.bigcommerce.com/developer/api-reference/rest/admin/overview)) allow you to manage transactions, modify store data, and act as store administrator. Example use cases include the following:
- Add and update products in a store
- Update a customer’s order and change the order status
- Create a coupon
- Manage a customer’s store account details
REST Storefront API
The [REST Storefront API](https://developer.bigcommerce.com/developer/api-reference/rest/storefront/carts) lets you manage customer carts, checkouts, and order information client-side. Example use cases include the following:
- Add an item with JavaScript to a shopper’s cart from a Stencil storefront
- Programmatically retrieve and display information to a customer about their recent order
- Update the billing address of a checkout
- Clear a customer’s current cart
GraphQL Storefront API
BigCommerce’s [GraphQL Storefront API](https://developer.bigcommerce.com/developer/docs/storefront/guides/graphql-storefront-api) lets you query and mutate products, customers, and carts, then launch a checkout on a headless storefront as well as from a native storefront’s frontend. Example use cases include the following:
- Add additional product data to a Stencil storefront
- Access customer data on the frontend of a site
- Manage shopper’s carts on a headless storefront
- Fetch category and brand details from a store’s frontend
Customer Login API
The [Customer Login API](https://developer.bigcommerce.com/developer/docs/storefront/guides/customer-authentication/customer-login) lets you programmatically sign customers in to a BigCommerce storefront. Example use cases include the following:
- Sign customers in to a BigCommerce store from a third-party account or a headless storefront
- Enable login using credentials other than email and password, such as a phone number
- Integrate a BigCommerce store with an SSO provider
Current Customer API
BigCommerce’s [Current Customer API](https://developer.bigcommerce.com/developer/docs/storefront/guides/customer-authentication/current-customer) lets you determine which customer is logged in to a storefront during a session.
- Confirm a customer’s identity in the browser
- Validate a customer’s identity to display specific information to them from an external app
API authentication and context
Make BigCommerce API requests in the context of the storefront, BigCommerce API server, or app server. Each of the following APIs listings links to its section of our [Authentication and Example Requests](https://developer.bigcommerce.com/developer/docs/overview/api-fundamentals/api-accounts#api-accounts) article, which contains the base URL of the API in question.