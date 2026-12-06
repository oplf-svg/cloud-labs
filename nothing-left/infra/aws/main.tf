# An empty bucket. It costs nothing while nothing is in it, and it is there only to be destroyed by the night. Nothing else:
# the night's identity may delete a bucket, but not change one, so a part such as a public access block of its own could not be
# taken away. S3 blocks public access to every new bucket by itself.
resource "aws_s3_bucket" "nothing_left" {
  bucket_prefix = "cloud-labs-nothing-left-"

  # The night may only delete what is empty: nothing is ever written into it.
  force_destroy = false
}
