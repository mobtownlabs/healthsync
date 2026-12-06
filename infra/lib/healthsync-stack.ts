import * as cdk from "aws-cdk-lib";
import * as ec2 from "aws-cdk-lib/aws-ec2";
import * as iam from "aws-cdk-lib/aws-iam";
import * as s3 from "aws-cdk-lib/aws-s3";
import * as ses from "aws-cdk-lib/aws-ses";
import * as ssm from "aws-cdk-lib/aws-ssm";
import { Construct } from "constructs";

export interface HealthsyncStackProps extends cdk.StackProps {
  /** owner/name of the GitHub repo allowed to deploy, e.g. mobtownlabs/healthsync */
  githubRepo: string;
  githubBranch: string;
  /**
   * The repo as GitHub's immutable OIDC subject names it, owner@ownerId/name@repoId.
   * Repos with use_immutable_subject send this form instead of owner/name.
   */
  githubImmutableRepo?: string;
  /** Set false if the account already has the token.actions.githubusercontent.com provider. */
  createGithubOidcProvider: boolean;
  /** Optional custom hostname. Without one the service uses <elastic-ip>.sslip.io. */
  domain?: string;
  /**
   * Optional domain to send invite and password reset email from, through Amazon SES.
   * The stack creates the SES identity; add the DKIM records it outputs to the domain's DNS.
   */
  emailDomain?: string;
}

/**
 * One small arm64 instance running Postgres, the web UI, the MCP server and Caddy in Docker.
 * No SSH: shell access is through SSM Session Manager. Secrets live in SSM Parameter Store.
 * GitHub Actions deploys with OIDC (no stored AWS keys) by uploading a tarball to S3 and
 * running deploy/remote-deploy.sh on the instance through SSM Run Command.
 */
export class HealthsyncStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props: HealthsyncStackProps) {
    super(scope, id, props);

    const vpc = new ec2.Vpc(this, "Vpc", {
      maxAzs: 1,
      natGateways: 0,
      subnetConfiguration: [{ name: "public", subnetType: ec2.SubnetType.PUBLIC, cidrMask: 24 }],
    });

    const bucket = new s3.Bucket(this, "Data", {
      encryption: s3.BucketEncryption.S3_MANAGED,
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      enforceSSL: true,
      versioned: true,
      removalPolicy: cdk.RemovalPolicy.RETAIN,
      lifecycleRules: [
        { prefix: "backups/", expiration: cdk.Duration.days(120), noncurrentVersionExpiration: cdk.Duration.days(30) },
        { prefix: "deploy/", expiration: cdk.Duration.days(30) },
      ],
    });

    const sg = new ec2.SecurityGroup(this, "Web", { vpc, description: "healthsync HTTPS", allowAllOutbound: true });
    sg.addIngressRule(ec2.Peer.anyIpv4(), ec2.Port.tcp(443), "HTTPS");
    sg.addIngressRule(ec2.Peer.anyIpv4(), ec2.Port.tcp(80), "ACME challenge and redirect to HTTPS");

    const role = new iam.Role(this, "InstanceRole", {
      assumedBy: new iam.ServicePrincipal("ec2.amazonaws.com"),
      managedPolicies: [iam.ManagedPolicy.fromAwsManagedPolicyName("AmazonSSMManagedInstanceCore")],
    });
    const paramArn = this.formatArn({ service: "ssm", resource: "parameter", resourceName: "healthsync/*" });
    role.addToPolicy(
      new iam.PolicyStatement({
        actions: ["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath", "ssm:PutParameter"],
        resources: [paramArn],
      }),
    );
    // Deleting an account removes that user's tokens (parameters under healthsync/tokens/u<id>/).
    role.addToPolicy(
      new iam.PolicyStatement({
        actions: ["ssm:DeleteParameter", "ssm:DeleteParameters"],
        resources: [this.formatArn({ service: "ssm", resource: "parameter", resourceName: "healthsync/tokens/u*" })],
      }),
    );
    if (props.emailDomain) {
      const identity = new ses.EmailIdentity(this, "EmailDomain", { identity: ses.Identity.domain(props.emailDomain) });
      identity.grantSendEmail(role);
      const dkim: [string, string][] = [
        [identity.dkimDnsTokenName1, identity.dkimDnsTokenValue1],
        [identity.dkimDnsTokenName2, identity.dkimDnsTokenValue2],
        [identity.dkimDnsTokenName3, identity.dkimDnsTokenValue3],
      ];
      dkim.forEach(([name, value], i) => {
        new cdk.CfnOutput(this, `EmailDkim${i + 1}`, { value: cdk.Fn.join("", [name, " CNAME ", value]) });
      });
    }
    role.addToPolicy(new iam.PolicyStatement({ actions: ["kms:Decrypt", "kms:Encrypt"], resources: ["*"],
      conditions: { StringEquals: { "kms:ViaService": `ssm.${this.region}.amazonaws.com` } } }));
    bucket.grantReadWrite(role);

    const userData = ec2.UserData.forLinux();
    userData.addCommands(
      "set -euxo pipefail",
      "dnf install -y docker git",
      "mkdir -p /usr/local/lib/docker/cli-plugins",
      "curl -fsSL https://github.com/docker/compose/releases/download/v2.29.7/docker-compose-linux-aarch64 -o /usr/local/lib/docker/cli-plugins/docker-compose",
      "chmod +x /usr/local/lib/docker/cli-plugins/docker-compose",
      "systemctl enable --now docker",
      "mkdir -p /opt/healthsync/releases",
      `REGION=${this.region}`,
      // Generate secrets once; never overwrite them.
      "for p in POSTGRES_PASSWORD SECRET_KEY; do",
      "  if ! aws ssm get-parameter --region $REGION --name /healthsync/config/$p >/dev/null 2>&1; then",
      "    aws ssm put-parameter --region $REGION --name /healthsync/config/$p --type SecureString --value \"$(openssl rand -hex 32)\"",
      "  fi",
      "done",
    );

    const instance = new ec2.Instance(this, "Host", {
      vpc,
      vpcSubnets: { subnetType: ec2.SubnetType.PUBLIC },
      instanceType: new ec2.InstanceType("t4g.small"),
      machineImage: ec2.MachineImage.latestAmazonLinux2023({ cpuType: ec2.AmazonLinuxCpuType.ARM_64 }),
      securityGroup: sg,
      role,
      userData,
      requireImdsv2: true,
      blockDevices: [
        { deviceName: "/dev/xvda", volume: ec2.BlockDeviceVolume.ebs(30, { encrypted: true, volumeType: ec2.EbsDeviceVolumeType.GP3 }) },
      ],
    });
    // Containers reach IMDS for the instance role through the Docker bridge: one extra hop.
    const cfn = instance.node.defaultChild as ec2.CfnInstance;
    cfn.addPropertyOverride("MetadataOptions", { HttpTokens: "required", HttpEndpoint: "enabled", HttpPutResponseHopLimit: 2 });

    const eip = new ec2.CfnEIP(this, "Ip", { instanceId: instance.instanceId });
    const domain = props.domain ?? cdk.Fn.join("", [cdk.Fn.join("-", cdk.Fn.split(".", eip.attrPublicIp)), ".sslip.io"]);

    const params: Record<string, string> = {
      HEALTHSYNC_DOMAIN: domain,
      PUBLIC_URL: cdk.Fn.join("", ["https://", domain]),
      OURA_REDIRECT_URI: cdk.Fn.join("", ["https://", domain, "/oauth/oura/callback"]),
      S3_BUCKET: bucket.bucketName,
    };
    for (const [name, value] of Object.entries(params)) {
      new ssm.StringParameter(this, `Param${name}`, { parameterName: `/healthsync/config/${name}`, stringValue: value });
    }

    // ---------------------------------------------------------------- GitHub OIDC deploy role
    const providerArn = `arn:aws:iam::${this.account}:oidc-provider/token.actions.githubusercontent.com`;
    const provider = props.createGithubOidcProvider
      ? new iam.OpenIdConnectProvider(this, "GithubOidc", {
          url: "https://token.actions.githubusercontent.com",
          clientIds: ["sts.amazonaws.com"],
        })
      : iam.OpenIdConnectProvider.fromOpenIdConnectProviderArn(this, "GithubOidc", providerArn);

    const deployRole = new iam.Role(this, "GithubDeployRole", {
      roleName: "healthsync-github-deploy",
      maxSessionDuration: cdk.Duration.hours(1),
      assumedBy: new iam.WebIdentityPrincipal(provider.openIdConnectProviderArn, {
        StringEquals: {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
          "token.actions.githubusercontent.com:sub": [props.githubRepo, props.githubImmutableRepo]
            .filter((r): r is string => !!r)
            .map((r) => `repo:${r}:ref:refs/heads/${props.githubBranch}`),
        },
      }),
    });
    bucket.grantPut(deployRole, "deploy/*");
    deployRole.addToPolicy(
      new iam.PolicyStatement({
        actions: ["ssm:SendCommand"],
        resources: [
          `arn:aws:ec2:${this.region}:${this.account}:instance/${instance.instanceId}`,
          `arn:aws:ssm:${this.region}::document/AWS-RunShellScript`,
        ],
      }),
    );
    deployRole.addToPolicy(new iam.PolicyStatement({ actions: ["ssm:GetCommandInvocation", "ssm:ListCommandInvocations"], resources: ["*"] }));

    new cdk.CfnOutput(this, "InstanceId", { value: instance.instanceId });
    new cdk.CfnOutput(this, "PublicUrl", { value: cdk.Fn.join("", ["https://", domain]) });
    new cdk.CfnOutput(this, "McpUrl", { value: cdk.Fn.join("", ["https://", domain, "/mcp"]) });
    new cdk.CfnOutput(this, "Bucket", { value: bucket.bucketName });
    new cdk.CfnOutput(this, "DeployRoleArn", { value: deployRole.roleArn });
  }
}
