// Where the dumps live (spec 06, slice 01). Deployed by hand, once, into its own resource group,
// rg-journey-backup, so deleting the app's resources never takes the backups with them:
//
//   az deployment group create --resource-group rg-journey-backup \
//     --template-file infra/backup.bicep --parameters storageAccountName=<unique name>
//
// See infra/README.md for the whole setup.

targetScope = 'resourceGroup'

@description('Globally unique: 3-24 lowercase letters and digits')
@minLength(3)
@maxLength(24)
param storageAccountName string

param location string = resourceGroup().location

// The repository's subject prefix, with its owner and repository IDs: GitHub's immutable subject,
// so a repository renamed or made again under the same name never gets the identity. Read it with
//   gh api repos/CarloseRochav/journey-log/actions/oidc/customization/sub --jq .sub_claim_prefix
@description('Subject prefix of the repository whose GitHub environments may write backups')
param githubSubjectPrefix string = 'repo:CarloseRochav@78558271/journey-log@1476204471'

@description('GitHub environments that may write: backup (nightly) and deploy (pre-migration dumps)')
param githubEnvironments array = ['backup', 'deploy']

// Days a blob is kept, by prefix. Each is longer than the immutability window, so no rule
// tries to delete a blob that cannot be deleted yet
var immutableDays = 7
var retention = [
  { prefix: 'nightly', days: 8 }
  { prefix: 'weekly', days: 35 }
  { prefix: 'monthly', days: 400 }
  { prefix: 'pre-migration', days: 60 }
]
var storageBlobDataContributor = 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: storageAccountName
  location: location
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: {
    // Hot: Cool charges for blobs deleted within 30 days, and nightly ones go after 8
    accessTier: 'Hot'
    allowBlobPublicAccess: false
    // No account key exists that could leak: only Entra ID identities reach the data
    allowSharedKeyAccess: false
    defaultToOAuthAuthentication: true
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
  }
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storage
  name: 'default'
  properties: {
    deleteRetentionPolicy: { enabled: true, days: 7 }
    containerDeleteRetentionPolicy: { enabled: true, days: 7 }
  }
}

resource container 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: 'backups'
  properties: { publicAccess: 'None' }
}

// For 7 days after it is written, a blob cannot be changed or deleted, not even by the
// workflow's identity. Unlocked, so you can shorten or remove it; never lock it from here
resource immutability 'Microsoft.Storage/storageAccounts/blobServices/containers/immutabilityPolicies@2023-05-01' = {
  parent: container
  name: 'default'
  properties: {
    immutabilityPeriodSinceCreationInDays: immutableDays
    allowProtectedAppendWrites: false
  }
}

resource lifecycle 'Microsoft.Storage/storageAccounts/managementPolicies@2023-05-01' = {
  parent: storage
  name: 'default'
  properties: {
    policy: {
      rules: [
        for rule in retention: {
          name: 'delete-${rule.prefix}'
          enabled: true
          type: 'Lifecycle'
          definition: {
            filters: {
              blobTypes: ['blockBlob']
              prefixMatch: ['${container.name}/${rule.prefix}/']
            }
            actions: {
              baseBlob: { delete: { daysAfterCreationGreaterThan: rule.days } }
            }
          }
        }
      ]
    }
  }
}

// The identity GitHub Actions signs in as, through OIDC: no secret is stored anywhere
resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-journey-backup'
  location: location
}

// Azure refuses concurrent writes of federated credentials of one identity
@batchSize(1)
resource federated 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2023-01-31' = [
  for environment in githubEnvironments: {
    parent: identity
    name: 'github-${environment}'
    properties: {
      issuer: 'https://token.actions.githubusercontent.com'
      subject: '${githubSubjectPrefix}:environment:${environment}'
      audiences: ['api://AzureADTokenExchange']
    }
  }
]

// Writes and reads blobs in this one container, nothing else in the subscription
resource writer 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: container
  name: guid(container.id, identity.id, storageBlobDataContributor)
  properties: {
    roleDefinitionId: subscriptionResourceId(
      'Microsoft.Authorization/roleDefinitions',
      storageBlobDataContributor
    )
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

// On the resource group: nothing in it can be deleted until the lock is removed by hand.
// It guards the resources, not the blobs; those the immutability policy guards
resource lock 'Microsoft.Authorization/locks@2020-05-01' = {
  name: 'keep-backups'
  properties: {
    level: 'CanNotDelete'
    notes: 'Backups of the journal (spec 06). Remove only to delete them on purpose.'
  }
}

output clientId string = identity.properties.clientId
output tenantId string = identity.properties.tenantId
output blobUrl string = '${storage.properties.primaryEndpoints.blob}${container.name}'
