// The app (spec 06, slice 02): a Container Apps environment on the Consumption plan, with
// `web` (nginx and the built app, public over HTTPS) and `api` (FastAPI, reachable only from
// inside the environment). Deployed into rg-journey; the backups live apart, in backup.bicep.
//
//   az deployment group create --resource-group rg-journey \
//     --template-file infra/main.bicep --parameters imageTag=<commit sha>
//
// The Neon URL and the login IP key are prompted for, never passed on the command line. See
// infra/README.md.

targetScope = 'resourceGroup'

param location string = resourceGroup().location

@description('Tag of both images on GHCR: the commit SHA they were built from')
@minLength(7)
param imageTag string

@description('Neon\'s pooled URL for journey_api, password included: postgresql://journey_api:…@…-pooler…/journey?sslmode=require')
@secure()
param databaseUrl string

@description('Key of the HMAC that keys login failures per client address (spec 06, "Login limit per IP"): from the vault, never on the command line')
@secure()
@minLength(32)
param loginIpKey string

@description('Public GHCR packages, so no registry credential is stored')
param imageRegistry string = 'ghcr.io/carloserochav'

var names = {
  logs: 'log-journey'
  environment: 'cae-journey'
  web: 'web'
  api: 'api'
}

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: names.logs
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
  }
}

// Consumption only: no workload profiles, billed per second of use, nothing while scaled to 0
resource environment 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: names.environment
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logs.properties.customerId
        sharedKey: logs.listKeys().primarySharedKey
      }
    }
  }
}

// Each check gets an answer from FastAPI itself, so it must be up, but only the startup probe
// needs the database: Neon wakes in a few seconds. Liveness and readiness stay on the port, so a
// Neon outage gives the API's own 503 {"status": "degraded"} and never a restart loop.
var apiProbes = [
  {
    type: 'Startup'
    httpGet: { path: '/api/health', port: 8000 }
    periodSeconds: 3
    timeoutSeconds: 5
    failureThreshold: 10
  }
  {
    type: 'Liveness'
    tcpSocket: { port: 8000 }
    periodSeconds: 10
    failureThreshold: 3
  }
  {
    type: 'Readiness'
    tcpSocket: { port: 8000 }
    periodSeconds: 5
    failureThreshold: 3
  }
]

resource api 'Microsoft.App/containerApps@2024-03-01' = {
  name: names.api
  location: location
  properties: {
    managedEnvironmentId: environment.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        // No public URL: only apps of this environment reach it
        external: false
        targetPort: 8000
        transport: 'http'
        // Plain HTTP from nginx, inside the environment; the browser's leg is HTTPS (web)
        allowInsecure: true
      }
      secrets: [
        { name: 'database-url', value: databaseUrl }
        { name: 'login-ip-key', value: loginIpKey }
      ]
    }
    template: {
      containers: [
        {
          name: 'api'
          image: '${imageRegistry}/journey-api:${imageTag}'
          // Argon2 wants the memory and the CPU at each login. 0.25 / 0.5Gi since spec 09, which
          // says when to go back to 0.5 / 1Gi
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
          env: [
            // Cookies stay Secure: JOURNEY_COOKIE_SECURE is left at its default, true
            { name: 'JOURNEY_DATABASE_URL', secretRef: 'database-url' }
            { name: 'JOURNEY_LOGIN_IP_KEY', secretRef: 'login-ip-key' }
            // A login without X-Client-IP is refused: nginx must not stop sending it unseen
            { name: 'JOURNEY_REQUIRE_CLIENT_IP', value: 'true' }
          ]
          probes: apiProbes
        }
      ]
      // Always one replica: from zero it takes ~40 s, past the app's 15 s (spec 09). Its probes
      // never query the database, so Neon still sleeps
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
}

resource web 'Microsoft.App/containerApps@2024-03-01' = {
  name: names.web
  location: location
  properties: {
    managedEnvironmentId: environment.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 80
        transport: 'http'
        // HTTP is redirected to HTTPS, on the managed certificate of the default domain
        allowInsecure: false
      }
    }
    template: {
      containers: [
        {
          name: 'web'
          image: '${imageRegistry}/journey-web:${imageTag}'
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
          env: [
            // Inside the environment the internal ingress picks the app by Host, which nginx
            // sets to this name (proxy_set_header Host $proxy_host)
            { name: 'API_UPSTREAM', value: 'http://${api.properties.configuration.ingress.fqdn}' }
            // nginx takes the client's address from the last X-Forwarded-For entry, which this
            // environment's ingress appends, from whatever peer: web has no other way in. Revisit
            // with a CDN or Front Door in front, or a VNet (spec 06, "Login limit per IP")
            { name: 'API_REAL_IP_FROM', value: '0.0.0.0/0' }
          ]
          // nginx's own page: the API has its own probes
          probes: [
            {
              type: 'Liveness'
              httpGet: { path: '/', port: 80 }
              periodSeconds: 10
              failureThreshold: 3
            }
            {
              type: 'Readiness'
              httpGet: { path: '/', port: 80 }
              periodSeconds: 5
              failureThreshold: 3
            }
          ]
        }
      ]
      scale: { minReplicas: 0, maxReplicas: 1 }
    }
  }
}

output url string = 'https://${web.properties.configuration.ingress.fqdn}'
output apiInternalFqdn string = api.properties.configuration.ingress.fqdn
