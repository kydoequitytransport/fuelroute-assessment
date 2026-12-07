from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("fuel", "0001_initial")]
    operations = [
        migrations.AlterField(model_name="fuelstation", name="latitude", field=models.FloatField(blank=True, null=True)),
        migrations.AlterField(model_name="fuelstation", name="longitude", field=models.FloatField(blank=True, null=True)),
        migrations.AlterField(model_name="fuelstation", name="price_per_gallon", field=models.DecimalField(decimal_places=6, max_digits=10)),
        migrations.AlterField(model_name="fuelstation", name="fuel_type", field=models.CharField(default="unspecified", max_length=40)),
        migrations.AddField(model_name="fuelstation", name="source_price_values", field=models.JSONField(blank=True, default=list)),
        migrations.AddField(model_name="fuelstation", name="source_record_count", field=models.PositiveIntegerField(default=1)),
        migrations.AddField(model_name="fuelstation", name="geocode_error", field=models.CharField(blank=True, max_length=500)),
        migrations.AddIndex(model_name="fuelstation", index=models.Index(fields=["state", "city"], name="fuel_state_city_idx")),
    ]
