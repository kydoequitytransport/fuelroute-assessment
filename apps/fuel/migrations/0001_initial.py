from django.db import migrations, models

class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(
            name="FuelStation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("external_id", models.CharField(max_length=128, unique=True)),
                ("name", models.CharField(blank=True, max_length=255)),
                ("address", models.CharField(blank=True, max_length=500)),
                ("city", models.CharField(blank=True, max_length=120)),
                ("state", models.CharField(blank=True, max_length=80)),
                ("latitude", models.FloatField()),
                ("longitude", models.FloatField()),
                ("price_per_gallon", models.DecimalField(decimal_places=3, max_digits=7)),
                ("fuel_type", models.CharField(default="regular", max_length=40)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"ordering": ["price_per_gallon"]},
        ),
        migrations.AddIndex(
            model_name="fuelstation",
            index=models.Index(fields=["latitude", "longitude"], name="fuel_fuelst_lat_lon_idx"),
        ),
        migrations.AddIndex(
            model_name="fuelstation",
            index=models.Index(fields=["price_per_gallon"], name="fuel_fuelst_price_idx"),
        ),
    ]
