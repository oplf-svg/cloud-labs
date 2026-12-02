// The official service icons that the blueprints show, each kept here unchanged in public/icons, from the package that its
// owner offers for architecture diagrams. They are not under this site's licence but under their owners' terms, quoted below
// and in /builds/third-party.txt. A test checks each file against its SHA-256, and that each one is used. Where no package
// has an icon for a node, or OFFICIAL is false, the node keeps the site's own glyph.

/** False: every node is drawn with the site's own glyphs again. The files stay in public/icons and in third-party.txt until
 * they are taken out too. */
export const OFFICIAL = true;

export interface IconPackage {
  owner: string;
  file: string;
  url: string;
  page: string;
  size: number;
  sha256: string;
  /** Read on the page, and in the package where it has them, on the day. */
  read: string;
  /** Their words about the icons, as written: terms where they give any. */
  terms: string[];
  /** What this file says about them itself. */
  note: string;
}

export const PACKAGES = {
  aws: {
    owner: "Amazon Web Services",
    file: "Icon-package_07312026.zip",
    url: "https://d1.awsstatic.com/onedam/marketing-channels/website/public/shared/architecture-icon-release/Icon-package_07312026.5846e92413caa21490223536cc97f1269e44fa92.zip",
    page: "https://aws.amazon.com/architecture/icons/",
    size: 13988918,
    sha256: "d2d166c453526471749d520e0db022c459abef759d2946cf2dd1d1c992dc6526",
    read: "2026-12-02",
    terms: [
      "We allow customers and partners to use these toolkits and assets to create architecture diagrams.",
      "Unless otherwise specified by AWS in a separate license, your right to use any software, data, documentation or other materials that you access or download through the AWS Site is subject to these Site Terms or, if you have an AWS account, the Agreement.",
    ],
    note: "The second sentence is from the AWS Site Terms, https://aws.amazon.com/terms/, which the page leads to; the page has no licence of its own for the icons.",
  },
  azure: {
    owner: "Microsoft",
    file: "Azure_Public_Service_Icons_V25.zip",
    url: "https://arch-center.azureedge.net/icons/Azure_Public_Service_Icons_V25.zip",
    page: "https://learn.microsoft.com/en-us/azure/architecture/icons/",
    size: 1045239,
    sha256: "f293d99252b3638557dd08ccbff9f2529083473d39b373fb2af29a7200351339",
    read: "2026-12-02",
    terms: [
      "Microsoft permits the use of these icons in architectural diagrams, training materials, or documentation. You may copy, distribute, and display the icons only for the permitted use unless granted explicit permission by Microsoft. Microsoft reserves all other rights.",
      "Don’t crop, flip or rotate icons", "Don’t distort or change icon shape in any way", "Don’t use Microsoft product icons to represent your product or service",
      "Yes, the full name of the service should always appear near the icon, but not so close that it looks like it’s overlapping the icon.",
    ],
    note: "All but the last are from Microsoft_Terms_of_Use.pdf in the package; the page says the same, with \"can\" for \"may\" and \"flip, or rotate\". The last is from Azure_Icons_FAQ.pdf in it. Each icon here has its service's name beside it.",
  },
  gcp: {
    owner: "Google",
    file: "core-products-icons.zip",
    url: "https://services.google.com/fh/files/misc/core-products-icons.zip",
    page: "https://cloud.google.com/icons",
    size: 318678,
    sha256: "6531a10f58bc599c24d9a455d81dd757c1a03c3c43da9cddf639b859c1c1eece",
    read: "2026-12-02",
    terms: [
      "Here you can find the Google Cloud product icons you need for your diagrams, technical documentation, and more.",
    ],
    note: "That is what the page says of them; it gives no terms for the icons, and the package has no file of terms.",
  },
} satisfies Record<string, IconPackage>;

export interface Icon {
  /** The service's name, which the node that shows the icon writes beside it. */
  service: string;
  package: keyof typeof PACKAGES;
  /** Where it is in the package. */
  from: string;
  sha256: string;
}

/** Each icon by the name the rules of the blueprint give it; the file is public/icons/<package>/<the last part of from>. */
export const ICONS = {
  "aws-cloudfront": { service: "Amazon CloudFront", package: "aws", from: "Architecture-Service-Icons_07312026/Arch_Networking-Content-Delivery/64/Arch_Amazon-CloudFront_64.svg", sha256: "664919982792a69058077eaf39240afd320bbcbd082d36a9148184ec32708cd5" },
  "aws-cloudfront-functions": { service: "CloudFront Functions", package: "aws", from: "Resource-Icons_07312026/Res_Networking-Content-Delivery/Res_Amazon-CloudFront_Functions_48.svg", sha256: "e3eea46293d72c34f0cd56d8890429ee7ec2b5c8fd85f13593d592f99d62ae10" },
  "aws-s3": { service: "Amazon S3", package: "aws", from: "Architecture-Service-Icons_07312026/Arch_Storage/64/Arch_Amazon-Simple-Storage-Service_64.svg", sha256: "b92c5101cc6565dd12df37655802279f8fba0c719279f62f93106d26750b36c6" },
  "aws-iam": { service: "AWS IAM", package: "aws", from: "Architecture-Service-Icons_07312026/Arch_Security-Identity/64/Arch_AWS-Identity-and-Access-Management_64.svg", sha256: "3135793557c065d0481a3985ccc0574b36278d56a2e2c5d59107d0d28f51b827" },
  "azure-static-web-apps": { service: "Azure Static Web Apps", package: "azure", from: "Azure_Public_Service_Icons/Icons/web/01007-icon-service-Static-Apps.svg", sha256: "c3075406ba25213b52f9fdbee5dfeb3cc31217be17a867ed6dca32020ec03646" },
  "azure-storage-account": { service: "Azure Storage account", package: "azure", from: "Azure_Public_Service_Icons/Icons/storage/10086-icon-service-Storage-Accounts.svg", sha256: "7190d3bb14ce30ce74bd0af873915830fe821e8c5f6ef6f3149e6f7cfb2aa4f7" },
  "gcp-cloud-storage": { service: "Cloud Storage", package: "gcp", from: "Unique Icons/Cloud Storage/SVG/Cloud_Storage-512-color.svg", sha256: "df42fc4b652cb133a4150bea7988aa965651d2c52fdfd141b6e8a359552eec8e" },
  "gcp-bigquery": { service: "BigQuery", package: "gcp", from: "Unique Icons/BigQuery/SVG/BigQuery-512-color.svg", sha256: "6c088a2a7afbfcab01918c959aad90d76835093cfc2ec8314bf7ba25b85aaae8" },
  "aws-lambda": { service: "AWS Lambda", package: "aws", from: "Architecture-Service-Icons_07312026/Arch_Compute/64/Arch_AWS-Lambda_64.svg", sha256: "5818c80cd8e7d08891a2492c7694f472ca914fb3a99d9ef8e597db0b37ad7f13" },
  "aws-dynamodb": { service: "Amazon DynamoDB", package: "aws", from: "Architecture-Service-Icons_07312026/Arch_Databases/64/Arch_Amazon-DynamoDB_64.svg", sha256: "ed169f049cc24c954cfbe3d14695d5b022558c45e5605936a565d1347c14b664" },
  "aws-cloudwatch": { service: "Amazon CloudWatch", package: "aws", from: "Architecture-Service-Icons_07312026/Arch_Management-Tools/64/Arch_Amazon-CloudWatch_64.svg", sha256: "a84b5b88172ab39170eaa6154345332d755758a37cda6a5580981cf679e01c0b" },
  "aws-eventbridge": { service: "Amazon EventBridge", package: "aws", from: "Architecture-Service-Icons_07312026/Arch_Application-Integration/64/Arch_Amazon-EventBridge_64.svg", sha256: "7e8eed6f3d27692c6abbfa2b04095760b727ba23a37d54129ef3530c001a9a1d" },
  "aws-systems-manager": { service: "AWS Systems Manager", package: "aws", from: "Architecture-Service-Icons_07312026/Arch_Management-Tools/64/Arch_AWS-Systems-Manager_64.svg", sha256: "2b8720205ebaa0ab034c512b5e09e15d72bdc808688257e70b58e5a8d0b4d466" },
  "aws-sns": { service: "Amazon SNS", package: "aws", from: "Architecture-Service-Icons_07312026/Arch_Application-Integration/64/Arch_Amazon-Simple-Notification-Service_64.svg", sha256: "f0781cd57174dd2ddfe2d2033566c73f5c0bf8192610eec5194e7a7756187dfe" },
  "aws-budgets": { service: "AWS Budgets", package: "aws", from: "Architecture-Service-Icons_07312026/Arch_Cloud-Financial-Management/64/Arch_AWS-Budgets_64.svg", sha256: "abd7ae4294832654d6c1819bc4b6d319847beb9dbc220006d91e365ed302f2c4" },
  "azure-postgresql": { service: "Azure Database for PostgreSQL", package: "azure", from: "Azure_Public_Service_Icons/Icons/databases/10131-icon-service-Azure-Database-PostgreSQL-Server.svg", sha256: "8232e8ecfbd607ce3b54646199805a823646d71e552f9aa71e7a3952cde35620" },
  "azure-key-vault": { service: "Azure Key Vault", package: "azure", from: "Azure_Public_Service_Icons/Icons/security/10245-icon-service-Key-Vaults.svg", sha256: "712b426f54f0fc50d0816dc79df709daa7ac5f93ccaf4e9b3527f627f6e9ad97" },
  "azure-monitor": { service: "Azure Monitor", package: "azure", from: "Azure_Public_Service_Icons/Icons/monitor/00001-icon-service-Monitor.svg", sha256: "1396f59a7d8fd7505a423842b987c9b343a092263d1ab5c7b0d94d58d8b17448" },
  "azure-logic-apps": { service: "Azure Logic Apps", package: "azure", from: "Azure_Public_Service_Icons/Icons/iot/02631-icon-service-Logic-Apps.svg", sha256: "3390e6337469e29d755a4077b64efcf0b0269ee871113417fd4458269351b438" },
  "azure-cost-management": { service: "Microsoft Cost Management", package: "azure", from: "Azure_Public_Service_Icons/Icons/general/10019-icon-service-Cost-Management.svg", sha256: "2eea56741367379e70fd785e1dba255bcf634ca9ca0bfaca70466ca74b76da51" },
} satisfies Record<string, Icon>;

export type IconName = keyof typeof ICONS;

/** Where the site serves an icon, and where it is in the repo under pages/public. */
export const iconPath = (name: IconName) => `/icons/${ICONS[name].package}/${ICONS[name].from.split("/").at(-1)}`;

/** The icons' part of third-party.txt: each package, where it is from, its terms, and each file taken from it. */
export function iconTerms(): string {
  const parts = Object.entries(PACKAGES).map(([id, pkg]) => {
    const files = Object.entries(ICONS)
      .filter(([, icon]) => icon.package === id)
      .map(([name, icon]) => `  ${iconPath(name as IconName).slice(1)}\n    from ${icon.from}\n    SHA-256 ${icon.sha256}`);
    return [
      `${pkg.owner}: ${pkg.file}`,
      `  ${pkg.url}`,
      `  ${pkg.size} bytes, SHA-256 ${pkg.sha256}`,
      `  In their words, from ${pkg.page}, read ${pkg.read}:`,
      ...pkg.terms.map((said) => `  "${said}"`),
      `  ${pkg.note}`,
      "Files taken from it, unchanged:",
      ...files,
    ].join("\n");
  });
  return ["Service icons of others that the blueprints show. They are not under this site's licence but under their owners' terms.\n", ...parts.map((part) => `${part}\n`)].join(`\n${"-".repeat(72)}\n\n`);
}
