// The identity of the deploy workflow (spec 06, slice 03): it may update the two apps of
// main.bicep, `api` and `web`, and nothing else. Deployed by hand, once, after main.bicep:
//
//   az deployment group create --resource-group rg-journey --template-file infra/deploy.bicep
//
// The pre-migration dump is written by the backup identity (backup.bicep), whose `deploy`
// credential reaches only the backup container. See infra/README.md.

targetScope = 'resourceGroup'

param location string = resourceGroup().location

// GitHub's immutable subject, as in backup.bicep
@description('Subject prefix of the repository whose deploy environment may update the apps')
param githubSubjectPrefix string = 'repo:CarloseRochav@78558271/journey-log@1476204471'

var containerAppsContributor = '358470bc-b998-42bd-ab17-a7e34c199c0f'

resource environment 'Microsoft.App/managedEnvironments@2024-03-01' existing = {
  name: 'cae-journey'
}

resource api 'Microsoft.App/containerApps@2024-03-01' existing = {
  name: 'api'
}

resource web 'Microsoft.App/containerApps@2024-03-01' existing = {
  name: 'web'
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-journey-deploy'
  location: location
}

resource federated 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2023-01-31' = {
  parent: identity
  name: 'github-deploy'
  properties: {
    issuer: 'https://token.actions.githubusercontent.com'
    subject: '${githubSubjectPrefix}:environment:deploy'
    audiences: ['api://AzureADTokenExchange']
  }
}

// On each app, not on the resource group: the identity can create nothing new. The environment
// too, because updating an app needs its join action (managedEnvironments/join/action)
resource onEnvironment 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: environment
  name: guid(environment.id, identity.id, containerAppsContributor)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', containerAppsContributor)
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource onApi 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: api
  name: guid(api.id, identity.id, containerAppsContributor)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', containerAppsContributor)
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource onWeb 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: web
  name: guid(web.id, identity.id, containerAppsContributor)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', containerAppsContributor)
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

output clientId string = identity.properties.clientId
output tenantId string = identity.properties.tenantId
